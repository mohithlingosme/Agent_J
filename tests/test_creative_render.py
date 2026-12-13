"""The renderer's four promises: measure, defer, never lie about a file, one at a time.

Nothing here needs a browser except the last test, which is the proof that the seam the other tests
drive is the same shape the real Chromium fills. :func:`render_svg` takes an injected ``screenshot``
callable precisely so that the guarantee "a failed render leaves no file" can be tested against every
kind of failure — including the ones a real browser cannot be made to produce on demand.
"""

from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief import locks
from lexbrief.creative import render, templates


def png_bytes(width: int = 8, height: int = 8, colour: tuple[int, int, int] = (8, 8, 8)) -> bytes:
    """A real PNG of exactly the requested pixels, built without an imaging package."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class Seam:
    """The injected browser: records what it was asked for, returns what the test decides."""

    def __init__(self, payload: bytes | None = None, error: Exception | None = None) -> None:
        self.payload = payload if payload is not None else png_bytes(40, 30)
        self.error = error
        self.calls: list[tuple[str, int, int, float, int]] = []

    def __call__(self, html, width, height, scale, timeout_ms):  # noqa: ANN001 - seam shape
        self.calls.append((str(html), int(width), int(height), float(scale), int(timeout_ms)))
        if self.error is not None:
            raise self.error
        return self.payload

    @property
    def hits(self) -> int:
        return len(self.calls)


@pytest.fixture()
def settings(tmp_path):
    return SimpleNamespace(
        logs_root=tmp_path / "logs",
        data_root=tmp_path,
        min_free_ram_mb=1,  # the gate is about the value, not about this machine's RAM
    )


SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30"/></svg>'


# -- capability ---------------------------------------------------------------


def test_probe_names_the_engine_and_costs_nothing(settings):
    facts = render.probe(settings=settings)
    assert facts["engine"] == "chromium-headless"
    assert facts["renderer"] == "local"
    assert facts["cost_inr"] == 0.0
    assert isinstance(facts["available"], bool)
    assert facts["detail"]
    # The two states are mutually exclusive and each explains itself to the owner.
    assert bool(facts["available"]) == bool(facts["browser_exe"])
    if not facts["available"]:
        assert "playwright install chromium" in facts["reason"]
        assert facts["reason"] in facts["detail"]
    assert facts["min_free_mb"] == 1


def test_probe_never_invents_a_quota_or_a_price(settings):
    """§28's honesty clause, applied to the renderer's own report."""
    facts = render.probe(settings=settings)
    assert set(facts) <= {
        "engine", "renderer", "available", "playwright", "browser_dir", "browser_exe", "detail",
        "reason", "free_mb", "min_free_mb", "cost_inr", "checked_at",
    }
    for banned in ("quota", "credits", "remaining", "price", "plan"):
        assert not any(banned in key for key in facts), f"{banned} would be an invented number"


def test_a_chromium_build_is_found_by_listing_not_by_launching(tmp_path, monkeypatch):
    """A capability question must not cost a browser launch. It is a directory read."""
    fake = tmp_path / "pw"
    exe = fake / "chromium-1248" / "chrome-win64" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"not really a browser")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(fake))
    assert render.chromium_executable() == str(exe)
    assert Path(render.chromium_path()).name == "chromium-1248"


def test_a_headless_shell_only_install_still_counts_as_a_renderer(tmp_path, monkeypatch):
    fake = tmp_path / "pw"
    exe = fake / "chromium-1200" / "chrome-headless-shell-win64" / "chrome-headless-shell.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(fake))
    assert render.chromium_executable() == str(exe)


def test_no_browser_root_means_no_executable_and_an_actionable_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nolocal"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    assert render.chromium_executable() == ""
    facts = render.probe(settings=None)
    assert facts["available"] is False
    assert "owner decision" in facts["reason"], "the fix is offered as a choice, not taken silently"


# -- reading a file's facts without a raster library ---------------------------


def test_a_png_reports_the_size_in_its_own_header(tmp_path):
    path = tmp_path / "p.png"
    path.write_bytes(png_bytes(37, 19))
    facts = render.image_facts(path)
    assert (facts["kind"], facts["width"], facts["height"]) == ("png", 37, 19)
    assert facts["bytes"] == path.stat().st_size and facts["exists"] is True


def test_each_supported_format_is_read_from_its_own_structure(tmp_path):
    gif = tmp_path / "a.gif"
    gif.write_bytes(b"GIF89a" + struct.pack("<HH", 12, 7) + b"\x00" * 20)
    assert (render.image_facts(gif)["width"], render.image_facts(gif)["height"]) == (12, 7)

    svg = tmp_path / "a.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 48"/>', encoding="utf-8")
    svg_facts = render.image_facts(svg)
    assert svg_facts["kind"] == "svg" and (svg_facts["width"], svg_facts["height"]) == (64, 48)

    jpg = tmp_path / "a.jpg"
    jpg.write_bytes(
        b"\xff\xd8\xff"
        + b"\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x01\x02\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff"
        + b"\xc0" + struct.pack(">H", 17) + b"\x08" + struct.pack(">HH", 23, 41) + b"\x03" + b"\x01\x11"
    )
    jpg_facts = render.image_facts(jpg)
    assert jpg_facts["kind"] == "jpg" and (jpg_facts["width"], jpg_facts["height"]) == (41, 23)


def test_a_jpeg_with_no_frame_marker_in_the_read_window_says_where_it_gave_up(tmp_path):
    """A SOF-free header is not reported as 0x0 with a blank explanation."""
    path = tmp_path / "quantisation.jpg"
    path.write_bytes(b"\xff\xd8\xff\xdb" + struct.pack(">H", 4) + b"\x00\x01")
    facts = render.image_facts(path)
    assert facts["kind"] == "jpg" and facts["width"] == 0
    assert facts["detail"] == "no SOF marker in the first 64 KB"


def test_a_webp_reports_its_canvas_from_whichever_chunk_carries_it(tmp_path):
    for tag, body, size in (
        (b"VP8X", b"\x00\x00\x00\x00" + (99).to_bytes(3, "little") + (49).to_bytes(3, "little"),
         (100, 50)),
        (b"VP8 ", b"\x00" * 6 + struct.pack("<H", 60) + struct.pack("<H", 40), (60, 40)),
    ):
        path = tmp_path / f"{tag.strip().decode()}.webp"
        path.write_bytes(
            b"RIFF" + struct.pack("<I", 4 + 8 + len(body)) + b"WEBP" + tag
            + struct.pack("<I", len(body)) + body
        )
        facts = render.image_facts(path)
        assert facts["kind"] == "webp", tag
        assert (facts["width"], facts["height"]) == size, tag


def test_an_unrecognised_file_says_so_instead_of_claiming_zero_pixels(tmp_path):
    path = tmp_path / "mystery.png"  # the suffix does not overrule the bytes
    path.write_bytes(b"MZ\x90\x00some executable")
    facts = render.image_facts(path)
    assert facts["kind"] == "bin" and facts["width"] == 0
    assert "unrecognised image header" in facts["detail"]


def test_a_missing_file_is_a_finding_not_an_exception(tmp_path):
    facts = render.image_facts(tmp_path / "never_written.png")
    assert facts["exists"] is False and facts["detail"] == "no such file"


def test_a_truncated_png_reports_the_truncation(tmp_path):
    path = tmp_path / "cut.png"
    path.write_bytes(png_bytes(9, 9)[:20])
    facts = render.image_facts(path)
    assert facts["kind"] == "png" and facts["detail"] == "truncated header"


def test_bytes_are_measured_the_same_way_as_files():
    assert render.image_facts_from_bytes(png_bytes(21, 11)) == (21, 11)
    assert render.image_facts_from_bytes(b"") == (0, 0)
    assert render.image_facts_from_bytes(b"garbage") == (0, 0)


# -- containers that are not pictures ---------------------------------------
#
# Phase 5 registers MP4s, WAVs, SRTs and VTTs as media assets, and the only reason a rendered clip
# can be *verified* rather than merely reported as done is that its length and size are read back out
# of the file. These build the headers by hand, because ffprobe is not installed here and the test
# must not need it either.


def mp4_bytes(*, seconds: float = 12.5, timescale: int = 1000, width: int = 1280,
              height: int = 720, lead: bytes = b"") -> bytes:
    """An ISO-BMFF file with a real ``mvhd`` and ``tkhd``, and nothing else.

    ``lead`` lets a test put a big ``mdat`` in front of the movie header, which is what FFmpeg writes
    unless it is asked for ``+faststart`` — the case that makes the reader look at the end of the file.
    """

    def box(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", 8 + len(body)) + tag + body

    movie  = bytes([0]) + b"\x00\x00\x00"
    movie += struct.pack(">II", 0, 0)                       # creation, modification
    movie += struct.pack(">I", timescale)                   # timescale, at offset 12
    movie += struct.pack(">I", int(seconds * timescale))    # duration, at offset 16
    movie += b"\x00" * 92
    track  = bytes([0]) + b"\x00\x00\x00"
    track += struct.pack(">III", 0, 0, 1)                   # creation, modification, track id
    track += b"\x00" * 4                                    # reserved
    track += struct.pack(">I", 5000)                        # duration
    track += b"\x00" * 8                                    # reserved
    track += struct.pack(">hhh", 0, 0, 256)                 # layer, alternate group, volume
    track += b"\x00" * 2                                    # reserved
    track += b"\x00" * 36                                   # the 36-byte matrix
    track += struct.pack(">II", width << 16, height << 16)  # 16.16 fixed point
    header = box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2avc1mp41")
    moov = box(b"moov", box(b"mvhd", movie) + box(b"trak", box(b"tkhd", track)))
    return header + lead + moov


def wav_bytes(*, seconds: float = 3.25, rate: int = 22050, channels: int = 1,
              sample_width: int = 2) -> bytes:
    byte_rate = rate * channels * sample_width
    payload = int(seconds * byte_rate)
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, byte_rate,
                                channels * sample_width, sample_width * 8)
    data = b"data" + struct.pack("<I", payload) + b"\x00" * payload
    body = b"WAVE" + fmt + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_a_movie_reports_its_length_and_picture_size_from_its_own_header(tmp_path):
    path = tmp_path / "scene.mp4"
    path.write_bytes(mp4_bytes())
    facts = render.image_facts(path)
    assert facts["kind"] == "mp4"
    assert facts["duration_seconds"] == pytest.approx(12.5)
    assert (facts["width"], facts["height"]) == (1280, 720)
    assert "mvhd" in facts["detail"] and "tkhd" in facts["detail"]


def test_a_movie_with_the_header_at_the_end_is_still_measured(tmp_path):
    """``+faststart`` is a suggestion, not a guarantee, so the tail window is read too."""
    path = tmp_path / "no_faststart.mp4"
    payload = b"\x11" * (70 * 1024)
    path.write_bytes(mp4_bytes(lead=struct.pack(">I", len(payload) + 8) + b"mdat" + payload))
    assert path.stat().st_size > 64 * 1024, "the header must be out of the first window to test this"
    facts = render.image_facts(path)
    assert facts["kind"] == "mp4"
    assert facts["duration_seconds"] == pytest.approx(12.5)
    assert (facts["width"], facts["height"]) == (1280, 720)
    assert facts["detail"].endswith("read from the end of the file")


def test_a_movie_that_says_nothing_about_its_length_reports_zero(tmp_path):
    """Zero means *not measured*. A file whose header cannot be read never gets a duration."""
    path = tmp_path / "stub.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00avc1mp41" + b"\x00" * 40)
    facts = render.image_facts(path)
    assert facts["kind"] == "mp4" and facts["duration_seconds"] == 0.0
    assert facts["width"] == 0 and "no movie header" in facts["detail"]


def test_a_wav_reports_seconds_from_its_declared_byte_rate(tmp_path):
    path = tmp_path / "narration.wav"
    path.write_bytes(wav_bytes(seconds=3.25))
    facts = render.image_facts(path)
    assert facts["kind"] == "wav"
    # The window is 64 KB and the file is 143 KB: the length comes from the chunk header, which is the
    # only way a real narration file can be measured without reading all of it into RAM.
    assert facts["duration_seconds"] == pytest.approx(3.25, abs=0.01)
    assert "22050 Hz" in facts["detail"]


def test_subtitle_files_are_their_own_kinds_not_binaries(tmp_path):
    srt = tmp_path / "captions.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:04,200\nA line.\n", encoding="utf-8")
    vtt = tmp_path / "captions.vtt"
    vtt.write_text("WEBVTT\n\n00:00.000 --> 00:04.200\nA line.\n", encoding="utf-8")
    assert render.image_facts(srt)["kind"] == "srt"
    assert render.image_facts(vtt)["kind"] == "vtt"


def test_an_ogg_or_matroska_file_claims_a_container_and_no_duration(tmp_path):
    """Recognised, not measured: walking those headers is not what this laptop needs today."""
    ogg = tmp_path / "voice.ogg"
    ogg.write_bytes(b"OggS\x00\x02" + b"\x00" * 20)
    webm = tmp_path / "clip.webm"
    webm.write_bytes(b"\x1aE\xdf\xa3" + b"\x00" * 40)
    assert render.image_facts(ogg)["kind"] == "ogg"
    assert render.image_facts(ogg)["duration_seconds"] == 0.0
    assert render.image_facts(webm)["kind"] == "webm"
    assert "length not read" in render.image_facts(webm)["detail"]


def test_a_sixty_four_kilobyte_window_is_all_a_large_file_costs(tmp_path, monkeypatch):
    """A 40 MB clip must not be read into memory to learn how big it is."""
    path = tmp_path / "big.mp4"
    path.write_bytes(mp4_bytes())
    reads: list[int] = []
    real_open = Path.open

    class Watched:
        def __init__(self, handle) -> None:  # noqa: ANN001 - a thin proxy
            self.handle = handle

        def read(self, size: int = -1) -> bytes:
            reads.append(size)
            return self.handle.read(size)

        def seek(self, *args):  # noqa: ANN001, ANN003
            return self.handle.seek(*args)

        def __enter__(self) -> "Watched":
            return self

        def __exit__(self, *exc) -> bool:  # noqa: ANN002
            return self.handle.__exit__(*exc)

    monkeypatch.setattr(Path, "open", lambda self, *a, **k: Watched(real_open(self, *a, **k)))
    facts = render.image_facts(path)
    assert facts["kind"] == "mp4"
    assert reads and max(reads) <= 64 * 1024, reads


# -- the page that gets screenshotted -----------------------------------------


def test_the_wrapping_page_is_self_contained_and_margin_free():
    """A body margin shifts the clip box; an external URL would break the offline promise."""
    doc = render.page_document(SVG)
    assert "margin:0" in doc and "overflow:hidden" in doc
    assert SVG in doc
    assert "<script" not in doc.lower()
    assert "http://" not in doc.replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert render.page_document("").endswith("<body></body></html>")


# -- rendering: the guarantees -------------------------------------------------


def test_a_successful_render_writes_the_file_it_measures(tmp_path, settings):
    seam = Seam(png_bytes(40, 30))
    target = tmp_path / "out" / "card.png"
    result = render.render_svg(
        SVG, target, width=40, height=30, settings=settings, screenshot=seam, use_lock=False
    )
    assert result.ok and result.status == render.STATUS_READY
    assert (result.width, result.height, result.bytes) == (40, 30, target.stat().st_size)
    assert result.engine == "injected" and result.attempts == ["screenshot"]
    assert result.as_dict()["cost_inr"] == 0.0
    assert target.read_bytes() == png_bytes(40, 30)
    assert not list(target.parent.glob("*.part")), "the atomic write leaves no half file"


def test_a_render_refuses_to_write_bytes_that_are_not_a_png(tmp_path, settings):
    """§21: no placeholder. A JPEG-shaped lie in a .png would be published as the card."""
    seam = Seam(b"\xff\xd8\xff\xe0" + b"pretend this is an image")
    target = tmp_path / "out" / "card.png"
    result = render.render_svg(
        SVG, target, width=40, height=30, settings=settings, screenshot=seam, use_lock=False
    )
    assert result.status == render.STATUS_FAILED
    assert "are not a PNG" in result.detail
    assert not target.exists() and not target.parent.exists()


def test_a_browser_that_ignored_the_requested_size_is_rejected(tmp_path, settings):
    """The row would promise 1080x1080 and the file would be something else entirely."""
    seam = Seam(png_bytes(41, 30))
    target = tmp_path / "card.png"
    result = render.render_svg(
        SVG, target, width=40, height=30, settings=settings, screenshot=seam, use_lock=False
    )
    assert result.status == render.STATUS_FAILED
    assert "asked for 40x30, the PNG measures 41x30" in result.detail
    assert not target.exists()


def test_the_device_pixel_ratio_sets_the_size_that_is_accepted(tmp_path, settings):
    seam = Seam(png_bytes(80, 60))
    target = tmp_path / "card.png"
    result = render.render_svg(
        SVG, target, width=40, height=30, scale=2.0, settings=settings, screenshot=seam,
        use_lock=False,
    )
    assert result.ok and (result.width, result.height) == (80, 60)
    assert seam.calls[0][3] == 2.0, "the ratio is handed to the browser, not applied afterwards"

    # And the 1x reply to a 2x request is the failure that would otherwise store a soft image.
    soft = Seam(png_bytes(40, 30))
    refused = render.render_svg(
        SVG, tmp_path / "soft.png", width=40, height=30, scale=2.0, settings=settings,
        screenshot=soft, use_lock=False,
    )
    assert refused.status == render.STATUS_FAILED and not (tmp_path / "soft.png").exists()


def test_an_empty_card_or_a_bad_size_never_reaches_the_browser(tmp_path, settings):
    seam = Seam()
    for svg, width, height, why in (
        ("", 40, 30, "SVG is empty"),
        ("   ", 40, 30, "SVG is empty"),
        (SVG, 0, 30, "bad size 0x30"),
        (SVG, 40, -1, "bad size 40x-1"),
    ):
        result = render.render_svg(
            svg, tmp_path / "x.png", width=width, height=height, settings=settings,
            screenshot=seam, use_lock=False,
        )
        assert result.status == render.STATUS_FAILED, why
        assert why in result.detail
    assert seam.hits == 0, "a request that cannot be honoured is not a reason to start a browser"


def test_low_memory_defers_the_render_instead_of_failing_it(tmp_path, settings, monkeypatch):
    """8 GB host: below the floor the answer is 'later', not 'broken'."""
    monkeypatch.setattr(render, "_free_mb", lambda: 120.0)
    seam = Seam()
    target = tmp_path / "card.png"
    result = render.render_svg(
        SVG, target, width=40, height=30, settings=settings, screenshot=seam,
        use_lock=False, min_free_mb=900,
    )
    assert result.status == render.STATUS_DEFERRED
    assert "120 MB free, below the 900 MB floor" in result.detail
    assert result.attempts == ["ram-gate"] and seam.hits == 0 and not target.exists()


def test_a_settings_floor_of_zero_disables_the_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "_free_mb", lambda: 1.0)
    result = render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30,
        settings=SimpleNamespace(min_free_ram_mb=0), screenshot=Seam(), use_lock=False,
    )
    assert result.ok, "min_free_ram_mb=0 is the owner's way of saying 'do not gate me'"
    assert render._floor(SimpleNamespace(min_free_ram_mb=0)) == 0


def test_a_failing_memory_read_does_not_block_the_render(tmp_path, settings, monkeypatch):
    monkeypatch.setattr(render, "_free_mb", lambda: None)
    assert render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=Seam(),
        use_lock=False,
    ).ok


def test_the_browser_error_text_survives_into_the_result(tmp_path, settings):
    seam = Seam(error=RuntimeError("browser closed before the page loaded"))
    result = render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=seam,
        use_lock=False,
    )
    assert result.status == render.STATUS_FAILED
    assert "RuntimeError: browser closed before the page loaded" in result.detail
    assert result.attempts == [], "attempts records steps that completed, not the one that broke"
    assert not (tmp_path / "card.png").exists()


def test_one_render_at_a_time_across_processes(tmp_path, settings):
    """§21's single-model-call rule, extended to the other heavy thing this host starts."""
    lock = render._lock_path(settings)
    locks.acquire(lock, force=True)
    try:
        seam = Seam()
        result = render.render_svg(
            SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=seam
        )
        assert result.status == render.STATUS_DEFERRED
        assert "a render is already running" in result.detail and seam.hits == 0
    finally:
        locks.release(lock)
    # Released, the very same request goes through.
    assert render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=Seam()
    ).ok


def test_a_stale_lock_from_a_crashed_run_is_reclaimed(tmp_path, settings):
    lock = render._lock_path(settings)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(
        '{"pid": 999999999, "started_at": "2026-12-12T00:00:00+00:00", "exe": "python.exe"}',
        encoding="utf-8",
    )
    assert locks.is_stale(lock) is True
    result = render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=Seam()
    )
    assert result.ok and result.attempts == ["lock", "screenshot"]
    assert not lock.exists(), "the render that reclaimed the lock also released it"


def test_the_lock_is_released_when_the_browser_throws(tmp_path, settings):
    seam = Seam(error=OSError("crash"))
    render.render_svg(
        SVG, tmp_path / "card.png", width=40, height=30, settings=settings, screenshot=seam
    )
    assert not render._lock_path(settings).exists()


# -- cards --------------------------------------------------------------------


def test_render_card_uses_the_dimensions_the_template_declared(tmp_path, settings):
    card = templates.card(
        {"headline": "Tribunal stays the award", "why_it_matters": "Contract enforcement"},
        template_name="square",
    )
    seam = Seam(png_bytes(card.width, card.height))
    result = render.render_card(
        card, tmp_path / "card.png", settings=settings, screenshot=seam, use_lock=False
    )
    assert result.ok
    assert seam.calls[0][1:3] == (card.width, card.height)
    assert (result.width, result.height) == (card.width, card.height)


def test_render_plan_answers_without_rendering(tmp_path, settings):
    card = templates.card({"headline": "Plan me"}, template_name="wide")
    before = {str(p) for p in tmp_path.rglob("*.png")}
    plan = render.render_plan(card, settings=settings)
    assert plan["cost_inr"] == 0.0
    assert plan["status"] in (render.STATUS_READY, render.STATUS_UNAVAILABLE, render.STATUS_DEFERRED)
    assert plan["size"] == [card.width, card.height]
    assert plan["svg_bytes"] > 0 and plan["engine"] == "chromium-headless"
    assert {str(p) for p in tmp_path.rglob("*.png")} == before, "a plan is not a render"


def test_json_ready_is_utf8_and_stable():
    import json

    text = render.json_ready({"detail": "₹0", "b": 1, "a": 2})
    assert "₹0" in text and "\\u" not in text
    assert json.loads(text) == {"detail": "₹0", "b": 1, "a": 2}
    assert text.index('"a"') < text.index('"b"'), "sorted keys make a report diffable"


# -- the drawn layout ----------------------------------------------------------


def _text_blocks(svg: str) -> list[tuple[float, float]]:
    """``(last baseline, font size)`` for every text block a card drew."""
    blocks: list[tuple[float, float]] = []
    for match in re.finditer(
        r'<text x="[-\d.]+" y="([-\d.]+)"[^>]*?font-size="([-\d.]+)"(.*?)</text>', svg, re.S
    ):
        baseline = float(match.group(1))
        baseline += sum(float(dy) for dy in re.findall(r'dy="([-\d.]+)"', match.group(3)))
        blocks.append((baseline, float(match.group(2))))
    return blocks


LONG_CARD = {
    "kicker": "LAW",
    "headline": "Tamil Nadu Discontinues High-Level Committee on Union-State Relations",
    "body": "This disbandment marks a step in the Tamil Nadu government's effort to redefine its "
    "relationship with the central government and focus on state-specific governance.",
    "quote": "The High-Level Committee on Union-State Relations is a non-statutory body.",
    "attribution": "Government Order",
    "footer": "livelaw",
}


def test_no_card_draws_its_deck_over_its_own_source_line():
    """A banner is 720 pixels tall, and a three-line headline leaves it one line of body.

    Measured from the drawing rather than from the template's intent, which is the only way this kind
    of defect gets caught: a fixed line count looked reasonable until a real headline filled it, and
    body text printed on top of the source line is not a card that got shorter — it is a card nobody
    can read. The footer is the lowest 30-pixel block; the deck is every 40-pixel one.
    """
    for name in ("square", "wide", "story"):
        blocks = _text_blocks(templates.card(LONG_CARD, template_name=name).svg)
        footer = max(base for base, size in blocks if size == 30)
        deck = [base for base, size in blocks if size == 40]
        assert deck, f"the {name} card drew no body text at all"
        assert max(deck) < footer - 12, f"the {name} card puts its body text on the footer"


def test_the_wide_card_reports_the_deck_it_could_not_fit():
    drawn = templates.card(LONG_CARD, template_name="wide")
    assert drawn.fit["body"]["lines"] == 1
    assert drawn.fit["body"]["truncated"] is True
    assert "body" in drawn.used, "one line still fits, so one line is drawn and named"


def test_a_headline_that_would_strand_one_word_is_set_smaller():
    """Twenty-nine characters need two lines at 66px and one at 58px — so 58px is the size."""
    size, lines, truncated = templates.fit_headline(
        "Stay applications disposed of", width=896, ladder=(66, 58, 50), max_lines=2
    )
    assert truncated is False, "stepping down is not the same as shortening"
    assert (size, len(lines)) == (58, 1), f"the ladder left a widow: {size}px {lines}"


def test_a_headline_that_balances_keeps_the_bigger_size():
    size, lines, truncated = templates.fit_headline(
        "Tribunal stays the award for two more weeks pending a hearing",
        width=896,
        ladder=(96, 84, 72, 62, 54),
        max_lines=4,
    )
    assert truncated is False
    assert size == 96 and len(lines) > 1
    assert len(lines[-1]) >= templates._WIDOW_RATIO * templates.chars_per_line(896, size)


def test_a_template_declares_every_slot_it_can_draw():
    """``slots`` is what the plan prints and what an owner reads, so it cannot be a subset."""
    for tpl in templates.TEMPLATES:
        values = dict(LONG_CARD, numbers=[("2024", 18.0), ("2026", 4.0)])
        drawn = templates.card(values, template_name=tpl.id)
        assert set(drawn.used) <= set(tpl.slots), f"{tpl.id} drew {set(drawn.used) - set(tpl.slots)}"


# -- the real thing -----------------------------------------------------------


@pytest.mark.skipif(
    not (render.chromium_executable() and render._module_importable("playwright")),
    reason="no local Chromium build on this machine: playwright install chromium is an owner choice",
)
def test_the_injected_seam_matches_what_chromium_actually_returns(tmp_path, settings):
    """The whole file is built on a seam; this is the test that the seam is the real shape."""
    card = templates.card(
        {
            "headline": "Supreme Court hears the on-tariff appeal",
            "lead": "The bench reserved its order on the stay application.",
            "why_it_matters": "Importers have a live question about duties paid under protest.",
            "domain": "courts",
            "state": "Maharashtra",
        },
        template_name="square",
    )
    target = tmp_path / "real.png"
    result = render.render_card(card, target, settings=settings)
    assert result.ok, result.detail
    assert result.engine == "chromium-headless"
    measured = render.image_facts(target)
    assert measured["kind"] == "png"
    assert (measured["width"], measured["height"]) == (card.width, card.height)
    assert result.bytes == target.stat().st_size > 1000
    assert result.as_dict()["cost_inr"] == 0.0 and measured["exists"] is True
