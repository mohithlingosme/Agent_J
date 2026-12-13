"""Turning an SVG card into a PNG with the browser that is already on this machine.

Rendering is the only part of the creative studio that needs something outside Python, and this
install already has it: :mod:`playwright` came in with the old social image route and stays because
this needs it, and a Chromium build sits in ``%LOCALAPPDATA%\\ms-playwright`` beside it. A headless
Chromium renders an SVG at
exactly the pixel size asked for, at ₹0, offline, with no account and no quota. Pillow is **not**
required for any of this — it is only a different route (direct raster drawing), and its absence is
reported rather than assumed away.

What this module guarantees:

* **A failed render leaves no file.** The PNG is written only from bytes that start with the PNG
  signature and carry the dimensions requested. There is no placeholder, no blank canvas and no
  earlier attempt left in place, because an image that looks like output is worse than no output.
* **Too little RAM defers, it does not crash.** Chromium is a few hundred MB of process. The free-memory
  floor is read from settings, the same floor the model gateway uses, and below it the result is
  ``deferred`` — the caller keeps its request and tries later.
* **One render at a time, across processes.** A lock file in ``data\\logs\\creative`` with the shared
  stale-reclaim rules, so two panels or a panel and a script cannot start two browsers on an 8 GB host.
* **The capability is measured, not asserted.** :func:`probe` reports what this machine can do right
  now, and :func:`render_svg` re-checks by doing: a browser that claims to exist and then refuses to launch
  produces ``unavailable`` with its actual error.
"""

from __future__ import annotations

import base64
import json
import os
import re
import struct
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from lexbrief import locks
from lexbrief.sysinfo import system_memory, utc_now

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# A browser launch is not a model call, but it is the other heaviest thing this host starts. Same
# defer-don't-crash shape, slightly lower floor, because Chromium needs less than a 7B model.
DEFAULT_MIN_FREE_MB = 900

_THREAD_LOCK = threading.Lock()

STATUS_READY = "ready"
STATUS_DEFERRED = "deferred"
STATUS_UNAVAILABLE = "unavailable"
STATUS_FAILED = "failed"


@dataclass
class RenderResult:
    """What happened when a card was asked to become a file."""

    status: str
    path: str = ""
    bytes: int = 0
    width: int = 0
    height: int = 0
    engine: str = ""
    seconds: float = 0.0
    detail: str = ""
    attempts: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == STATUS_READY

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "path": self.path,
            "bytes": self.bytes,
            "width": self.width,
            "height": self.height,
            "engine": self.engine,
            "seconds": self.seconds,
            "detail": self.detail,
            "attempts": list(self.attempts),
            "cost_inr": 0.0,
        }


# --------------------------------------------------------------------------
# capability
# --------------------------------------------------------------------------


def _module_importable(name: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _browser_dirs() -> list[Path]:
    """Where Playwright puts its downloads, on this OS or a configured override."""
    roots: list[Path] = []
    override = str(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "") or "").strip()
    if override:
        roots.append(Path(override))
    local = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    if local:
        roots.append(Path(local) / "ms-playwright")
    roots.append(Path.home() / ".cache" / "ms-playwright")
    found: list[Path] = []
    for root in roots:
        try:
            if root.is_dir():
                found.append(root)
        except OSError:
            continue
    return found


#: Where a Playwright Chromium build puts its binary, per platform and per release era.
#: ``chrome-win64`` and ``chrome-linux64`` are the current spellings — the build on this machine is
#: ``chromium-1248/chrome-win64/chrome.exe`` — while the un-suffixed ones are kept for an older
#: ``playwright install``, and the headless-shell forms matter because a headless launch uses that
#: build when the full browser is absent.
_BUILD_GLOBS: tuple[str, ...] = (
    "chrome-win*/chrome.exe",
    "chrome-win*/headless_shell.exe",
    "chrome-headless-shell-*/chrome-headless-shell.exe",
    "chrome-linux*/chrome",
    "chrome-linux*/headless_shell",
    "chrome-headless-shell-*/chrome-headless-shell",
    "chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
)


def chromium_executable() -> str:
    """A usable Chromium binary on disk, or ``""`` when there is none.

    A directory listing is all this needs: the presence of a browser under a ``chromium-*`` folder is
    exactly what ``playwright`` itself resolves. Launching a browser to answer a capability question
    would cost a second and a few hundred MB per probe, so the probe stays cheap and
    :func:`render_svg` is where the launch is actually tested.
    """
    for root in _browser_dirs():
        try:
            folders = sorted(
                (p for p in root.glob("chromium*") if p.is_dir()),
                key=lambda p: p.name,
                reverse=True,
            )
        except OSError:
            continue
        for folder in folders:
            for pattern in _BUILD_GLOBS:
                try:
                    hits = list(folder.glob(pattern))
                except OSError:
                    continue
                for hit in hits:
                    if hit.is_file():
                        return str(hit)
    return ""


def chromium_path() -> str:
    """The build folder holding :func:`chromium_executable`, for a report that names a revision."""
    exe = chromium_executable()
    if not exe:
        return ""
    folder = Path(exe).parent
    for parent in Path(exe).parents:
        if str(parent.name).lower().startswith("chromium"):
            return str(parent)
    return str(folder)


def probe(*, settings: Any = None) -> dict[str, Any]:
    """What this machine can render right now, with the reason if it cannot."""
    playwright = _module_importable("playwright")
    exe = chromium_executable()
    browser = chromium_path() if exe else ""
    available = playwright and bool(exe)
    reason = ""
    if not available:
        missing = []
        if not playwright:
            missing.append("the `playwright` package is not in this venv")
        if not exe:
            searched = ", ".join(str(root) for root in _browser_dirs()) or "no browser root"
            missing.append(
                f"no Chromium build under {searched} (playwright install chromium downloads it"
                " — an owner decision, not automatic)"
            )
        reason = " and ".join(missing)
    free: float | None
    try:
        free = system_memory().get("available_mb")
    except Exception:  # a memory read that fails must not hide the capability answer
        free = None
    floor = _floor(settings)
    return {
        "engine": "chromium-headless",
        "renderer": "local",
        "available": bool(available),
        "playwright": bool(playwright),
        "browser_dir": browser,
        "browser_exe": exe,
        "detail": reason or f"headless Chromium at {exe}",
        "reason": reason,
        "free_mb": free,
        "min_free_mb": floor,
        "cost_inr": 0.0,
        "checked_at": utc_now(),
    }


# --------------------------------------------------------------------------
# image facts, without a raster library
# --------------------------------------------------------------------------


def image_facts(path: Path | str) -> dict[str, Any]:
    """Width, height, duration and kind, read from the file header.

    No Pillow, no imaging package, no ffprobe: PNG's IHDR, JPEG's SOF marker, GIF's logical screen
    descriptor, WebP's RIFF chunks, SVG's ``width``/``viewBox``, an MP4's ``moov``/``mvhd``/``tkhd``
    boxes and a WAV's ``fmt `` chunk are each a few bytes or one regex. This is what the media library
    stores, so an asset's dimensions and its length come from the file rather than from what the
    caller hoped it would be — which is the only reason a rendered clip can be *verified* rather than
    merely reported as done.
    """
    file = Path(path)
    out: dict[str, Any] = {
        "path": str(file),
        "exists": file.is_file(),
        "bytes": 0,
        "kind": "",
        "width": 0,
        "height": 0,
        "duration_seconds": 0.0,
        "detail": "",
    }
    if not out["exists"]:
        out["detail"] = "no such file"
        return out
    out["bytes"] = file.stat().st_size
    # Read the window, not the file: a rendered clip is tens of megabytes and this runs on a laptop
    # whose whole free-memory floor is measured in hundreds of them.
    with file.open("rb") as handle:
        head = handle.read(64 * 1024)
    kind, size, seconds, detail = _sniff(head, file.suffix.lower(), out["bytes"])
    if kind in ("mp4", "mov") and (not seconds or size == (0, 0)) and out["bytes"] > len(head):
        # ffmpeg writes the movie header at the end of the file unless it is asked for +faststart, so
        # the first window can hold a minute of picture and no facts at all. Look at the other end.
        tail_bytes = min(1024 * 1024, out["bytes"])
        with file.open("rb") as handle:
            handle.seek(out["bytes"] - tail_bytes)
            tail = handle.read(tail_bytes)
        tail_dims, tail_seconds, tail_note = _moov_scan(tail)
        gained = []
        if tail_seconds and not seconds:
            seconds = tail_seconds
            gained.append(f"{round(tail_seconds, 3)}s")
        if tail_dims != (0, 0) and size == (0, 0):
            size = tail_dims
            gained.append(f"{tail_dims[0]}x{tail_dims[1]}")
        if gained:
            detail = f"{', '.join(gained)} read from the end of the file"
    out["kind"] = kind
    out["width"], out["height"] = size
    out["duration_seconds"] = seconds
    out["detail"] = detail
    return out


def _sniff(head: bytes, suffix: str, total_bytes: int = 0) -> tuple[str, tuple[int, int], float, str]:
    """(kind, pixel size, duration, how it knows) — the whole of the no-codec fact read.

    The duration is ``0.0`` for a still image and for any container whose length this function
    declines to guess at. A zero here means *not measured*, and callers must say so rather than
    treat it as a clip of no length.
    """
    if head[:8] == PNG_SIGNATURE:
        if len(head) >= 24:
            width, height = struct.unpack(">II", head[16:24])
            return "png", (int(width), int(height)), 0.0, ""
        return "png", (0, 0), 0.0, "truncated header"
    if head[:3] == b"\xff\xd8\xff":
        size = _jpeg_size(head)
        return ("jpg", size, 0.0, "" if size != (0, 0) else "no SOF marker in the first 64 KB")
    if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
        width, height = struct.unpack("<HH", head[6:10])
        return "gif", (int(width), int(height)), 0.0, ""
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        size = _webp_size(head)
        return ("webp", size, 0.0, "" if size != (0, 0) else "unrecognised WebP chunk")
    if head[4:8] == b"ftyp":
        return _mp4_facts(head, suffix)
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return _wav_facts(head, total_bytes)
    if head[:4] == b"OggS":
        # A real Ogg stream, but its length needs the page timestamps walked. Claiming the container
        # without a duration is honest; claiming a duration from the file size is not.
        return "ogg", (0, 0), 0.0, "Ogg container; length not read from page timestamps"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "webm", (0, 0), 0.0, "Matroska/WebM container; length not read from SeekHead"
    text = head.decode("utf-8", "replace").lstrip()
    if text.startswith("WEBVTT"):
        return "vtt", (0, 0), 0.0, "WebVTT cue file"
    if text.startswith("<?xml") or "<svg" in text[:400]:
        return "svg", _svg_size(text), 0.0, "vector"
    if suffix == ".svg" or text.startswith("<svg"):
        return "svg", _svg_size(text), 0.0, "vector"
    if suffix in (".srt",) and _SUBRIP.search(text):
        return "srt", (0, 0), 0.0, "SubRip cue file"
    return "bin", (0, 0), 0.0, f"unrecognised image header ({head[:4]!r})"


_SUBRIP = re.compile(r"^\s*\d+\s*\r?\n\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->")


def _mp4_facts(head: bytes, suffix: str) -> tuple[str, tuple[int, int], float, str]:
    """Kind, picture size and length from an ISO-BMFF file's own ``mvhd``/``tkhd`` headers."""
    brand = head[8:12].decode("latin-1", "replace").strip() or "?"
    # QuickTime's own brand is the only case worth a separate kind: everything else this sniffing
    # recognises is an ISO-BMFF file, and MP4 is the name that says so.
    kind = "mov" if (brand.startswith("qt") or suffix == ".mov") else "mp4"
    size, seconds, note = _moov_scan(head)
    parts = [f"brand {brand}", note or "no movie header in this window"]
    return kind, size, round(seconds, 3), ", ".join(parts)


def _moov_scan(payload: bytes) -> tuple[tuple[int, int], float, str]:
    """((width, height), seconds, how it knows) from any window that holds the movie header.

    The header boxes are *found by tag* rather than by walking the box tree, because a window taken
    from the end of a file starts partway through a box and an aligned walk would find nothing. Every
    value still has to look like a real one: a stray ``mvhd`` inside a media payload parses to
    nonsense, and nonsense is rejected here so the caller reports *not measured* instead of a
    duration that the file does not have.
    """
    seconds = _mvhd_seconds(payload)
    size = _tkhd_size(payload)
    notes = []
    if seconds:
        notes.append(f"{round(seconds, 3)}s from mvhd")
    if size != (0, 0):
        notes.append(f"{size[0]}x{size[1]} from tkhd")
    return size, seconds, "; ".join(notes)


def _mvhd_seconds(payload: bytes) -> float:
    """The movie header's duration, honouring version 0's 32-bit and version 1's 64-bit fields."""
    start = payload.find(b"mvhd")
    if start < 4 or start + 36 > len(payload):
        return 0.0
    body = payload[start + 4 :]
    version = body[0]
    if version == 1:
        if len(body) < 36:
            return 0.0
        timescale = int.from_bytes(body[24:28], "big")
        duration = int.from_bytes(body[28:36], "big")
    elif version in (0, 2, 3):
        if len(body) < 20:
            return 0.0
        timescale = int.from_bytes(body[12:16], "big")
        duration = int.from_bytes(body[16:20], "big")
    else:
        return 0.0
    # A movie is a whole number of ticks at a sane rate, and no explainer this platform builds runs
    # for a year. Anything outside this is a false tag hit, not a measurement.
    if not (1 <= timescale <= 1_000_000) or not (0 < duration <= timescale * 86_400):
        return 0.0
    return duration / timescale


def _tkhd_size(payload: bytes) -> tuple[int, int]:
    """The first track header's width/height, which are 16.16 fixed point near the end of the box."""
    start = payload.find(b"tkhd")
    # 4 bytes of tag, then the version-0 layout puts height's last byte at body offset 84.
    if start < 4 or start + 4 + 84 > len(payload):
        return (0, 0)
    body = payload[start + 4:]
    offset = 28 if body[0] == 1 else 20  # version 1 widens the two date fields
    if len(body) < offset + 64:
        return (0, 0)
    width = int.from_bytes(body[offset + 56 : offset + 60], "big") >> 16
    height = int.from_bytes(body[offset + 60 : offset + 64], "big") >> 16
    if not (0 < width <= 16384 and 0 < height <= 16384):
        return (0, 0)  # an audio track's tkhd, or a false tag hit — either way, not a picture size
    return (width, height)


def _wav_facts(head: bytes, total_bytes: int = 0) -> tuple[str, tuple[int, int], float, str]:
    """Seconds from the declared byte rate and the ``data`` chunk's own recorded length.

    The length comes from the chunk header rather than from how many bytes fell inside the read
    window, because that window is 64 KB and a WAV of any useful narration is longer than it.
    """
    index = 12
    byte_rate = 0
    sample_rate = 0
    channels = 0
    data_size = 0
    for _ in range(512):
        if index + 8 > len(head):
            break
        # A RIFF chunk is tag-then-length, which is the opposite order to an ISO-BMFF box — the two
        # live in different functions precisely so nobody has to remember which is which mid-parse.
        tag = head[index : index + 4]
        size = int.from_bytes(head[index + 4 : index + 8], "little")
        body = index + 8
        if size < 0 or body > len(head):
            break
        if tag == b"fmt " and size >= 16 and body + 16 <= len(head):
            channels = int.from_bytes(head[body : body + 2], "little")
            sample_rate = int.from_bytes(head[body + 4 : body + 8], "little")
            byte_rate = int.from_bytes(head[body + 8 : body + 12], "little")
        elif tag == b"data":
            # The chunk records the whole length even when the read window stops short of it, and the
            # file size caps it, so a narration WAV reports its real seconds from a 64 KB window.
            data_size = min(size, max(0, total_bytes - body)) if total_bytes else size
        if size == 0:
            break
        index = body + size + (size % 2)  # RIFF chunks pad to an even length
    if byte_rate > 0 and data_size > 0:
        return "wav", (0, 0), round(data_size / byte_rate, 3), (
            f"{sample_rate} Hz, {channels} channel(s), {data_size} B of samples"
        )
    return "wav", (0, 0), 0.0, "WAVE header without a readable fmt/data pair"


def _jpeg_size(head: bytes) -> tuple[int, int]:
    i = 2
    while i + 9 < len(head):
        if head[i] != 0xFF:
            i += 1
            continue
        marker = head[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = struct.unpack(">H", head[i + 2 : i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", head[i + 5 : i + 9])
            return int(width), int(height)
        i += 2 + length
    return (0, 0)


def _webp_size(head: bytes) -> tuple[int, int]:
    start = 12
    while start + 8 <= len(head):
        tag = head[start : start + 4]
        length = struct.unpack("<I", head[start + 4 : start + 8])[0]
        body = head[start + 8 : start + 8 + length]
        if tag == b"VP8X" and len(body) >= 10:
            width = 1 + int.from_bytes(body[4:7], "little")
            height = 1 + int.from_bytes(body[7:10], "little")
            return width, height
        if tag == b"VP8 " and len(body) >= 10:
            width = struct.unpack("<H", body[6:8])[0] & 0x3FFF
            height = struct.unpack("<H", body[8:10])[0] & 0x3FFF
            return width, height
        if tag == b"VP8L" and len(body) >= 5:
            bits = int.from_bytes(body[1:5], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        start += 8 + length + (length % 2)
    return (0, 0)


_SIZE_ATTR = re.compile(r'\b(width|height)\s*=\s*["\']?([\d.]+)(px)?["\']?', re.I)
_VIEWBOX = re.compile(r'viewBox\s*=\s*["\']([^"\']+)["\']', re.I)


def _svg_size(text: str) -> tuple[int, int]:
    tag = text[: text.find(">") + 1] if ">" in text else text[:400]
    attrs = {m.group(1).lower(): float(m.group(2)) for m in _SIZE_ATTR.finditer(tag)}
    if attrs.get("width") and attrs.get("height"):
        return int(attrs["width"]), int(attrs["height"])
    match = _VIEWBOX.search(tag)
    if match:
        parts = [float(p) for p in re.split(r"[,\s]+", match.group(1).strip()) if p]
        if len(parts) == 4:
            return int(parts[2]), int(parts[3])
    return (0, 0)


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def page_document(svg: str) -> str:
    """Wrap a card in the smallest HTML that renders it at its own size.

    ``margin:0`` and ``overflow:hidden`` are the whole trick: any body margin shifts the clip box and
    the PNG comes out with a stripe of white down one edge. The SVG keeps its own width/height, so the
    screenshot clip matches the template's declared pixel size exactly.
    """
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        "<style>html,body{margin:0;padding:0;background:transparent;overflow:hidden}"
        "svg{display:block}</style></head><body>" + str(svg or "") + "</body></html>"
    )


def _chromium_shot(
    html: str, width: int, height: int, scale: float, timeout_ms: int
) -> bytes:
    """The real browser call. Kept this small so :func:`render_svg` can be tested without it."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                viewport={"width": int(width), "height": int(height)},
                device_scale_factor=float(scale) or 1.0,
            )
            page.set_content(html, wait_until="load", timeout=timeout_ms * 1000)
            page.wait_for_timeout(60)
            shot = page.screenshot(
                type="png", clip={"x": 0, "y": 0, "width": int(width), "height": int(height)}
            )
        finally:
            browser.close()
    return bytes(shot)


def _atomic_write(path: Path, payload: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def render_svg(
    svg: str,
    destination: Path | str,
    *,
    width: int,
    height: int,
    scale: float = 1.0,
    settings: Any = None,
    screenshot: Callable[..., bytes] | None = None,
    min_free_mb: int | None = None,
    use_lock: bool = True,
    timeout_ms: int = 15000,
) -> RenderResult:
    """Render one SVG document to ``destination`` as a PNG.

    ``screenshot`` is the seam a test uses instead of a browser; production leaves it ``None`` and
    gets :func:`_chromium_shot`. A replacement takes the same five arguments — the page document, the
    declared width and height, the device pixel ratio and the timeout — and returns PNG bytes.
    ``destination`` and its parents are created only on success.
    """
    import time

    started = time.time()
    target = Path(destination)
    attempts: list[str] = []
    shot = screenshot or _chromium_shot
    engine = "chromium-headless" if screenshot is None else "injected"

    if not str(svg or "").strip():
        return RenderResult(
            STATUS_FAILED, engine=engine, detail="nothing to render: the SVG is empty",
            attempts=attempts,
        )
    if width <= 0 or height <= 0:
        return RenderResult(
            STATUS_FAILED, engine=engine, detail=f"bad size {width}x{height}", attempts=attempts
        )

    floor = int(min_free_mb if min_free_mb is not None else _floor(settings))
    free = _free_mb()
    if free is not None and floor and free < floor:
        return RenderResult(
            STATUS_DEFERRED,
            engine=engine,
            detail=(
                f"{round(free)} MB free, below the {floor} MB floor set for a browser launch."
                " Nothing was started and no file was written; re-run when memory is freer."
            ),
            attempts=["ram-gate"],
        )

    lock_path = _lock_path(settings) if use_lock else None
    acquired = False
    if lock_path is not None:
        try:
            locks.acquire(lock_path, reclaim_stale=True, label="another render")
            acquired = True
            attempts.append("lock")
        except locks.LockHeld as exc:
            return RenderResult(
                STATUS_DEFERRED,
                engine=engine,
                detail=f"a render is already running: {exc}",
                attempts=attempts,
            )

    try:
        if screenshot is None and not chromium_path():
            return RenderResult(
                STATUS_UNAVAILABLE,
                engine=engine,
                detail=probe(settings=settings)["reason"] or "no local renderer",
                attempts=attempts,
            )
        with _THREAD_LOCK:
            payload = shot(
                page_document(svg), int(width), int(height), float(scale or 1.0), int(timeout_ms)
            )
        attempts.append("screenshot")
    except Exception as exc:  # noqa: BLE001 - the browser's own failure text is the finding
        return RenderResult(
            STATUS_UNAVAILABLE if screenshot is None and not chromium_path() else STATUS_FAILED,
            engine=engine,
            detail=f"{type(exc).__name__}: {exc}"[:400],
            attempts=attempts,
            seconds=round(time.time() - started, 3),
        )
    finally:
        if acquired and lock_path is not None:
            locks.release(lock_path)

    if not payload or payload[:8] != PNG_SIGNATURE:
        return RenderResult(
            STATUS_FAILED,
            engine=engine,
            detail=(
                f"the browser returned {len(payload or b'')} bytes that are not a PNG."
                " No file was written — a placeholder image would be a lie about the output."
            ),
            attempts=attempts,
            seconds=round(time.time() - started, 3),
        )
    declared = image_facts_from_bytes(payload)
    # ``scale`` is the device pixel ratio, so asking for a 1080-wide card at scale 2 should produce a
    # 2160-wide PNG. The measurement below is against that expectation, not against the raw size:
    # a browser that quietly ignored the ratio would otherwise store a half-resolution image under a
    # filename that promises full.
    ratio = float(scale or 1.0)
    expected = (round(int(width) * ratio), round(int(height) * ratio))
    if declared != expected:
        return RenderResult(
            STATUS_FAILED,
            engine=engine,
            detail=(
                f"asked for {expected[0]}x{expected[1]}, the PNG measures"
                f" {declared[0]}x{declared[1]}."
                " Refusing to store an image whose size is not what the template declared."
            ),
            attempts=attempts,
            seconds=round(time.time() - started, 3),
        )

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(target, payload)
    except OSError as exc:
        return RenderResult(
            STATUS_FAILED,
            engine=engine,
            detail=f"could not write {target}: {exc}",
            attempts=attempts,
            seconds=round(time.time() - started, 3),
        )
    return RenderResult(
        STATUS_READY,
        path=str(target),
        bytes=len(payload),
        width=declared[0],
        height=declared[1],
        engine=engine,
        seconds=round(time.time() - started, 3),
        detail="rendered",
        attempts=attempts,
    )


def render_card(
    card: Any,
    destination: Path | str,
    **kwargs: Any,
) -> RenderResult:
    """Render a :class:`lexbrief.creative.templates.Card` at its own declared size."""
    return render_svg(
        card.svg,
        destination,
        width=int(card.width),
        height=int(card.height),
        **kwargs,
    )


def image_facts_from_bytes(payload: bytes) -> tuple[int, int]:
    if not payload or payload[:8] != PNG_SIGNATURE or len(payload) < 24:
        return (0, 0)
    width, height = struct.unpack(">II", payload[16:24])
    return int(width), int(height)


def _floor(settings: Any) -> int:
    """The free-memory floor to honour, with ``0`` meaning *no floor*.

    The distinction matters and a truthiness test loses it: ``min_free_ram_mb = 0`` is an owner
    turning the gate off, while an absent or unusable value is the default. Reading ``0`` as
    "unset" would put the gate back up and defer a render the owner just asked for unconditionally.
    """
    value = getattr(settings, "min_free_ram_mb", None)
    if value is None or not str(value).strip():
        return DEFAULT_MIN_FREE_MB
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_MIN_FREE_MB


def _free_mb() -> float | None:
    try:
        return system_memory().get("available_mb")
    except Exception:  # noqa: BLE001 - a failed read must not block a render
        return None


def _lock_path(settings: Any) -> Path:
    root = Path(getattr(settings, "logs_root", "data/logs")) / "creative"
    return root / "render.lock"


# --------------------------------------------------------------------------
# reports
# --------------------------------------------------------------------------


def render_plan(card: Any, *, settings: Any = None) -> dict[str, Any]:
    """What would happen if this card were rendered now, without doing it."""
    facts = probe(settings=settings)
    free, floor = facts.get("free_mb"), facts.get("min_free_mb") or 0
    status = STATUS_READY
    detail = "would render now"
    if not facts["available"]:
        status, detail = STATUS_UNAVAILABLE, facts["reason"]
    elif free is not None and floor and free < floor:
        status, detail = STATUS_DEFERRED, f"{round(free)} MB free, below the {floor} MB floor"
    return {
        "template": getattr(card, "template", ""),
        "size": [getattr(card, "width", 0), getattr(card, "height", 0)],
        "status": status,
        "detail": detail,
        "engine": facts["engine"],
        "svg_bytes": len(str(getattr(card, "svg", "")).encode("utf-8")),
        "fit": dict(getattr(card, "fit", {}) or {}),
        "omitted": list(getattr(card, "omitted", []) or []),
        "cost_inr": 0.0,
    }


def json_ready(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True)
