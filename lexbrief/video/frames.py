"""Scene frames: the storyboard drawn by the browser this machine already has.

A board says what each scene shows and for how long. This module turns that into one PNG per scene and
nothing more. The templates, the palettes, the text measurement and the headless Chromium all belong to
:mod:`lexbrief.creative`; a video frame is a card whose canvas is the video's shape. What lives here is
the mapping from a scene to a template's slots, the placement of a card on a canvas of a different
shape, and a ``preview.html`` an owner can watch before any encoder is involved.

Four rules:

* **One picture per scene, from text the board already holds.** A scene fills a template's slots with
  its own ``text``, the rest of its ``narration``, and the numbers or quotation the storyboard carried
  through in ``card``. No scene gains a sentence, a figure or a picture that the stored brief did not
  have; if a template's slot cannot be filled it is left out and named in ``omitted``.
* **A frame is claimed only when its file says so.** :func:`lexbrief.creative.render.render_svg` already
  refuses to write a PNG whose measured size is not what was asked for, and this module adds no claim of
  its own: ``ready`` means a row in ``media_assets`` whose bytes are on disk at that address.
* **A machine that cannot draw is not asked N times.** The first deferred or unavailable result stops the
  batch and the remaining scenes stay ``not_attempted``, because on an 8 GB host a second browser launch
  will not succeed where the first one did — it will only make the owner wait.
* **The preview is a checkpoint, not a promise.** It plays the frames in order at the storyboard's
  estimated timings, and it says on screen that there is no audio yet and which scenes have no picture.
  It cannot be mistaken for the finished video, and it needs no encoder to open.

Nothing here uploads, posts, or calls a paid endpoint. Rendering is local Chromium, and every returned
structure carries ``cost_inr = 0.0``.
"""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.creative import library
from lexbrief.creative import render as drawing
from lexbrief.creative import templates
from lexbrief.creative.studio import LOCAL_LICENCE
from lexbrief.sysinfo import utc_now
from lexbrief.video import storyboard


class FramesError(Exception):
    """A board that cannot become frames at all — as distinct from a scene that has nothing to show."""


#: Scenes that need a layout of their own. Every other kind is drawn on the format's card template.
KIND_TEMPLATES: dict[str, str] = {"chart": "chart", "quote": "quote"}

#: A scene whose spoken words run past its on-screen line shows the remainder as body text — below this
#: many words the remainder is a clause, and a card with a dangling clause reads worse than the headline.
BODY_MIN_WORDS = 4

#: A frame with no picture is a hole in the edit, so this is the default canvas rather than nothing.
FALLBACK_CANVAS: tuple[int, int] = (1080, 1080)

DEFAULT_PALETTE = templates.DEFAULT_PALETTE
DEFAULT_SCALE = 1.0

#: Frame statuses a report can carry. ``planned`` and ``not_attempted`` are states, not failures.
FRAME_STATUSES: tuple[str, ...] = (
    "planned",
    drawing.STATUS_READY,
    drawing.STATUS_DEFERRED,
    drawing.STATUS_FAILED,
    drawing.STATUS_UNAVAILABLE,
    "not_attempted",
    "not_requested",
    "empty",
    "failed",
)

#: Statuses that mean "this scene has no picture and the report is not going to change that".
UNUSABLE_STATUSES = ("empty", "failed", drawing.STATUS_FAILED, drawing.STATUS_UNAVAILABLE)


# --------------------------------------------------------------------------
# from scene to card
# --------------------------------------------------------------------------


def _text(value: object, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _words(value: object) -> int:
    return len([word for word in str(value or "").split() if word.strip()])


def _slot_text(value: object) -> str:
    """A slot's content as one readable line, pairs included, for reports and previews."""
    if isinstance(value, Mapping):
        return _text(" · ".join(f"{k}: {v}" for k, v in value.items()), 240)
    if isinstance(value, (tuple, list)) and not isinstance(value, (str, bytes)):
        parts = []
        for item in value:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                parts.append(f"{_text(item[0], 60)}={_text(item[1], 20)}")
            else:
                parts.append(_text(item, 60))
        return _text(" · ".join(parts), 240)
    return _text(value, 240)


def _safe(value: object) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip())[:80] or "unassigned"


def palette(name: str = DEFAULT_PALETTE) -> Any:
    """The palette object for a name, falling back to the house palette."""
    key = str(name or DEFAULT_PALETTE).strip().lower()
    return templates.PALETTES.get(key) or templates.PALETTES[DEFAULT_PALETTE]


def canvas_for_scene(scene: Mapping[str, Any], board: Mapping[str, Any] | None = None) -> list[int]:
    """The frame size this scene must be drawn at — the format's, whatever card it borrows.

    One canvas for the whole film is what lets the assembly concat without a scaler per input, so the
    size comes from the board and not from whichever template the scene happens to use.
    """
    for source in (scene.get("size"), dict((board or {}).get("format") or {}).get("pixels")):
        if isinstance(source, Sequence) and not isinstance(source, (str, bytes)) and len(source) == 2:
            width, height = int(source[0] or 0), int(source[1] or 0)
            if width > 0 and height > 0:
                return [width, height]
    spec = storyboard.format_for(str((board or {}).get("format_id") or storyboard.DEFAULT_FORMAT))
    return [spec.width, spec.height]


#: Words that make a stored figure an estimate. A bar has a height, and a height reads as an exact
#: amount: "more than 100 enterprises" drawn as a bar of 100 states a number the brief did not state.
HEDGED_QUANTITY: tuple[str, ...] = (
    "more than",
    "less than",
    "at least",
    "at most",
    "up to",
    "over",
    "under",
    "nearly",
    "about",
    "around",
    "approximately",
    "roughly",
    "close to",
    "as many as",
    "as low as",
    "at least",
    "some",
    "several",
)

#: One number per figure. Two numbers in one string mean the sentence relates them, and a bar cannot
#: hold the relation without somebody choosing which number the axis is.
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _figure(value: object) -> tuple[str, float, str] | None:
    """(original, value, unit) for a string that states exactly one unhedged quantity, else ``None``.

    The unit is the rest of the string with the digits taken out — ``"rs cr"`` for "Rs 71.7 Cr",
    ``"aqi"`` for "369 AQI" — which is what makes two figures comparable enough to share an axis.
    """
    text = _text(value, 200)
    if not text:
        return None
    lowered = text.lower()
    if any(hedge in lowered for hedge in HEDGED_QUANTITY):
        return None
    hits = list(_FIGURE.finditer(text))
    if len(hits) != 1:
        return None
    hit = hits[0]
    try:
        number = float(hit.group(0).replace(",", ""))
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    remainder = (text[: hit.start()] + " " + text[hit.end():]).lower()
    unit = " ".join(word for word in re.findall(r"[a-z₹$%]+", remainder))
    return text, number, unit.strip()


def chart_rows(numbers: Sequence[object]) -> list[tuple[str, float]]:
    """The figures a bar chart may honestly draw, or nothing at all.

    Pairs and ``{"label":…, "value":…}`` shapes go straight through — that is what
    :mod:`lexbrief.creative.templates` asks for. Bare strings are admitted only when the whole set
    shares a unit, because six rupee figures beside one headcount is a chart that compares things it
    has no right to compare. Anything hedged, double-numbered or mixed is refused here and listed on
    the card instead.
    """
    rows: list[tuple[str, float]] = []
    units: list[str] = []
    declared: list[tuple[str, float]] = []
    for item in list(numbers or []):
        if isinstance(item, Mapping):
            label = _text(item.get("label") or item.get("name") or item.get("x"), 120)
            raw = item.get("value", item.get("y"))
            if label and isinstance(raw, (int, float)) and not isinstance(raw, bool):
                declared.append((label, float(raw)))
                units.append(_text(label, 40).lower())
            continue
        if isinstance(item, (tuple, list)) and len(item) >= 2 and isinstance(item[1], (int, float)):
            declared.append((_text(item[0], 120), float(item[1])))
            units.append(_text(item[0], 40).lower())
            continue
        parsed = _figure(item)
        if parsed:
            rows.append((parsed[0], parsed[1]))
            units.append(parsed[2])
    if declared:
        return declared
    if len(rows) < 2 or len(set(units)) != 1:
        return []
    return rows


def _scene_figures(scene: Mapping[str, Any]) -> list[Any]:
    card = dict(scene.get("card") or {})
    values = card.get("numbers") or []
    return list(values) if isinstance(values, Sequence) else []


def format_template(scene: Mapping[str, Any], board: Mapping[str, Any] | None = None) -> str:
    """The card the format declared for this shape of video."""
    declared = _text(scene.get("template"), 40).lower()
    if declared:
        return declared
    fmt = dict((board or {}).get("format") or {})
    return _text(fmt.get("template"), 40) or templates.DEFAULT_TEMPLATE


def template_for_scene(
    scene: Mapping[str, Any],
    board: Mapping[str, Any] | None = None,
    *,
    piece: Mapping[str, Any] | None = None,
) -> str:
    """Which of the existing card layouts draws this scene.

    A chart is a chart and a quote is a quote in every shape of video, but only when there is something
    honest to draw: figures that will not share an axis become the format's text card, and a quotation
    with no words in it does the same. Anything else takes the template the format declared, so a
    vertical short is not drawn with a banner's line lengths.
    """
    return drawing_for_scene(scene, board, piece=piece)[0]


def drawing_for_scene(
    scene: Mapping[str, Any],
    board: Mapping[str, Any] | None = None,
    *,
    piece: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any], str]:
    """(template, slots, note) for one scene — the note says when the picture is not the beat's first choice.

    Kept as one function so the template and its slots can never disagree, which is the failure mode of
    a chart card handed a list of strings or a quote card handed an empty quotation.
    """
    kind = _text(scene.get("kind"), 40).lower()
    card = dict(scene.get("card") or {})
    source = _text(dict(piece or {}).get("source_line"), 160)
    if kind == "chart":
        figures = _scene_figures(scene)
        rows = chart_rows(figures)
        if rows:
            return (
                "chart",
                {"headline": _text(scene.get("text"), 120), "numbers": rows, "footnote": source},
                "",
            )
        listed = "; ".join(_text(item, 60) for item in figures if _text(item, 60))
        return (
            format_template(scene, board),
            {
                "headline": _text(scene.get("text"), 120),
                "body": _text(listed, 700),
                "kicker": kicker_for_scene(scene),
            },
            "the stored figures do not share a unit, or are stated as estimates, so they are listed on"
            " the card instead of drawn as bars",
        )
    if kind == "quote":
        quote = _text(card.get("quote"), 900) or _text(scene.get("text"), 900)
        attribution = _text(card.get("attribution"), 160)
        if quote:
            return (
                "quote",
                {"quote": quote, "attribution": attribution, "footer": "" if attribution else source},
                "",
            )
        return (
            format_template(scene, board),
            {
                "headline": _text(scene.get("text"), 400),
                "body": body_for_scene(scene),
                "kicker": kicker_for_scene(scene),
            },
            "the stored quote has no words in it, so the scene is drawn as a text card rather than"
            " empty quotation marks",
        )
    filled = {
        "headline": _text(scene.get("text"), 400),
        "body": body_for_scene(scene),
        "kicker": kicker_for_scene(scene),
        "footer": "",
    }
    return format_template(scene, board), {k: v for k, v in filled.items() if v}, ""


def kicker_for_scene(scene: Mapping[str, Any]) -> str:
    """``part 2 of 3`` when one stored field runs over more than one card, and nothing otherwise.

    This belongs on the picture: two scenes continuing one argument have to look like that, or the
    viewer is left to guess whether the second card is a second point.
    """
    parts = int(scene.get("parts") or 1)
    part = int(scene.get("part") or 1)
    if parts <= 1:
        return ""
    return f"part {part} of {parts}"


def body_for_scene(scene: Mapping[str, Any]) -> str:
    """The spoken words the on-screen line does not carry.

    The card shows the scene's opening sentence, so when the narration runs past it the remainder has to
    be on the picture or the viewer hears a sentence the frame denies. Nothing is summarised: this is the
    stored chunk with its own first sentence removed, verbatim.
    """
    spoken = _text(scene.get("narration"), 1200)
    shown = _text(scene.get("text"), 400)
    if not spoken or spoken == shown:
        return ""
    head = shown.rstrip("…").strip()
    if head and spoken.startswith(head):
        rest = spoken[len(head):].lstrip(" ,;:.—-").strip()
    else:
        rest = spoken if _words(spoken) > _words(shown) + 2 else ""
    return rest if _words(rest) >= BODY_MIN_WORDS else ""


def slots_for_scene(
    scene: Mapping[str, Any],
    *,
    board: Mapping[str, Any] | None = None,
    piece: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The template slots this scene fills — each one traceable to a stored field.

    ``chart`` and ``quote`` read the values the storyboard carried in ``scene["card"]`` rather than the
    sentence the narration turns, because a chart needs the figures and a quote needs the words as
    spoken, not its first clause. The footnote on those two cards is the stored source line: a number
    and a quotation are the two things on screen a viewer is entitled to see attributed.
    """
    return drawing_for_scene(scene, board, piece=piece)[1]


def place(
    card: Any,
    *,
    canvas: Sequence[int],
    palette_name: str = DEFAULT_PALETTE,
) -> dict[str, Any]:
    """One card, centred on a frame of the format's own size.

    Most scenes need nothing done to them: a wide template on a 1280x720 board is already the frame. A
    square chart inside a landscape film is scaled into the canvas as a nested SVG — the card's own
    ``viewBox`` is kept, so its text keeps its measured line breaks instead of being reflowed by a
    different width, and ``letterbox`` records the share of the frame the card does not cover.
    """
    width, height = int(canvas[0]), int(canvas[1])
    pal = palette(palette_name)
    declared = [int(card.width), int(card.height)]
    if declared == [width, height]:
        return {
            "mode": "exact",
            "box": [0, 0, width, height],
            "scale": 1.0,
            "letterbox": 0.0,
            "card": declared,
            "svg": card.svg,
        }
    if declared[0] <= 0 or declared[1] <= 0:
        raise FramesError(f"the {card.template} card declared an impossible size {declared}")
    ratio = min(width / declared[0], height / declared[1])
    drawn = [max(1, round(declared[0] * ratio)), max(1, round(declared[1] * ratio))]
    box = [round((width - drawn[0]) / 2), round((height - drawn[1]) / 2), drawn[0], drawn[1]]
    inner = re.sub(r'\swidth="\d+"', f' width="{drawn[0]}"', card.svg, count=1)
    inner = re.sub(r'\sheight="\d+"', f' height="{drawn[1]}"', inner, count=1)
    inner = inner.replace("<svg ", f'<svg x="{box[0]}" y="{box[1]}" ', 1)
    document = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"'
        f' viewBox="0 0 {width} {height}" role="img">'
        f'<rect width="{width}" height="{height}" fill="{pal.background}"/>{inner}</svg>'
    )
    return {
        "mode": "fit",
        "box": box,
        "scale": round(ratio, 4),
        "letterbox": round(1 - (drawn[0] * drawn[1]) / float(width * height), 4),
        "card": declared,
        "svg": document,
    }


def frame_document(
    scene: Mapping[str, Any],
    *,
    board: Mapping[str, Any] | None = None,
    piece: Mapping[str, Any] | None = None,
    palette_name: str = DEFAULT_PALETTE,
    brand: str = templates.WORDMARK,
) -> dict[str, Any]:
    """The SVG for one scene, with everything the card measured alongside it.

    Returns ``status: "empty"`` rather than raising when the scene has nothing to show: a board can
    carry a scene whose field was blank in the brief, and the honest frame for that is no frame.
    """
    board = dict(board or {})
    position = int(scene.get("position") or 0)
    asset_id = _text(scene.get("asset_id"), 80) or storyboard.scene_identity(
        item_id=_text(board.get("item_id"), 80),
        project_id=_text(board.get("project_id"), 80),
        position=position,
    )
    canvas = canvas_for_scene(scene, board)
    name, slots, note = drawing_for_scene(scene, board, piece=piece)
    frame: dict[str, Any] = {
        "position": position,
        "kind": _text(scene.get("kind"), 40),
        "part": int(scene.get("part") or 1),
        "parts": int(scene.get("parts") or 1),
        "scene_id": asset_id,
        "asset_id": asset_id,
        "template": name,
        "palette": str(palette_name or DEFAULT_PALETTE).strip().lower(),
        "source_field": _text(scene.get("source_field"), 80),
        "canvas": canvas,
        "frame": list(canvas),
        "start_seconds": float(scene.get("start_seconds") or 0.0),
        "duration_seconds": float(scene.get("duration_seconds") or 0.0),
        "timing_basis": _text(scene.get("timing_basis"), 60),
        "caption": _text(scene.get("narration"), 1200),
        "slots": {key: _slot_text(value) for key, value in slots.items()},
        "degraded": note,
        "svg": "",
        "placement": {},
        "used": [],
        "omitted": [],
        "fit": {},
        "alt": "",
        "status": "planned",
        "error": "",
        "cost_inr": 0.0,
    }
    if not any(str(value).strip() for value in slots.values()):
        frame.update(
            {"status": "empty", "error": f"nothing stored in '{frame['source_field']}' to show"}
        )
        return frame
    card = templates.card(slots, template_name=name, palette=frame["palette"], brand=brand)
    placed = place(card, canvas=canvas, palette_name=frame["palette"])
    frame.update(
        {
            "svg": placed["svg"],
            "placement": placed,
            "used": list(card.used),
            "omitted": list(card.omitted),
            "fit": dict(card.fit),
            "alt": templates.alt_text(card, headline=_text(scene.get("text"), 200)),
        }
    )
    return frame


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------


def plan(
    board: Mapping[str, Any],
    *,
    piece: Mapping[str, Any] | None = None,
    settings: Any = None,
    palette_name: str = DEFAULT_PALETTE,
    brand: str = templates.WORDMARK,
    scale: float = DEFAULT_SCALE,
) -> dict[str, Any]:
    """Every frame the board asks for, drawn as far as SVG — no browser, no file, no database.

    The plan is what a dry run shows and what :func:`draw` starts from. Each frame reports the slots it
    filled, what the card had to shorten, and the address its PNG would be written to, so an owner can
    read the whole edit before a single process starts.
    """
    board = dict(board or {})
    renderer = drawing.probe(settings=settings)
    item_id = _text(board.get("item_id"), 80)
    ratio = float(scale) or DEFAULT_SCALE
    frames: list[dict[str, Any]] = []
    warnings: list[str] = [str(item) for item in (board.get("warnings") or [])]
    if board.get("blocked"):
        return _blank_report(
            item_id=item_id,
            project_id=_text(board.get("project_id"), 80),
            format_id=_text(board.get("format_id"), 40),
            renderer=renderer,
            settings=settings,
            blocked_reason=_text(board.get("reason") or board.get("blocked"), 240),
            scale=ratio,
            can_draw=bool(renderer.get("available")),
        )
    for scene in list(board.get("scenes") or []):
        try:
            frame = frame_document(
                scene, board=board, piece=piece, palette_name=palette_name, brand=brand
            )
        except (templates.TemplateError, FramesError) as exc:
            canvas = canvas_for_scene(scene, board)
            frame = {
                "position": int(scene.get("position") or 0),
                "kind": _text(scene.get("kind"), 40),
                "part": int(scene.get("part") or 1),
                "parts": int(scene.get("parts") or 1),
                "scene_id": _text(scene.get("asset_id"), 80),
                "asset_id": _text(scene.get("asset_id"), 80),
                "template": template_for_scene(scene, board),
                "canvas": canvas,
                "frame": canvas,
                "start_seconds": float(scene.get("start_seconds") or 0.0),
                "duration_seconds": float(scene.get("duration_seconds") or 0.0),
                "caption": _text(scene.get("narration"), 1200),
                "svg": "",
                "status": "failed",
                "error": str(exc)[:300],
                "cost_inr": 0.0,
            }
            warnings.append(f"scene {frame['position']} has no picture: {frame['error']}")
        frame["path"] = (
            str(
                library.path_for_asset(
                    item_id=item_id, asset_id=frame["asset_id"], kind="png", settings=settings
                )
            )
            if item_id and frame["asset_id"]
            else ""
        )
        frame["pixels"] = [
            int(round(frame["canvas"][0] * ratio)),
            int(round(frame["canvas"][1] * ratio)),
        ]
        if frame.get("degraded"):
            warnings.append(f"scene {frame['position']}: {frame['degraded']}")
        frames.append(frame)
    empty = sum(1 for frame in frames if frame["status"] == "empty")
    failed = sum(1 for frame in frames if frame["status"] == "failed")
    canvases = sorted({tuple(frame["canvas"]) for frame in frames})
    if len(canvases) > 1:
        warnings.append(
            f"the board asks for {len(canvases)} different frame sizes {canvases}; assembly scales and"
            " pads each input so the film stays one resolution"
        )
    if empty:
        warnings.append(
            f"{empty} scene(s) have nothing stored to show and will be cut from the film rather than"
            " filled with a decorative card"
        )
    if not frames:
        warnings.append("the board holds no scenes, so there is nothing to draw or assemble")
    return {
        "kind": "frames-plan",
        "applied": False,
        "item_id": item_id,
        "project_id": _text(board.get("project_id"), 80),
        "format_id": _text(board.get("format_id"), 40),
        "title": _text(board.get("title"), 200),
        "blocked": False,
        "canvas": list(frames[0]["canvas"]) if frames else list(FALLBACK_CANVAS),
        "scale": ratio,
        "frames": frames,
        "frame_count": len(frames),
        "planned": sum(1 for frame in frames if frame["status"] == "planned"),
        "empty": empty,
        "failed": failed,
        "ready": 0,
        "deferred": 0,
        "not_attempted": 0,
        "not_requested": sum(1 for frame in frames if frame["status"] == "not_requested"),
        "bytes": 0,
        "complete": False,
        "stopped_at": {},
        "renderer": renderer,
        "can_draw": bool(renderer.get("available")),
        "warnings": warnings,
        "media_root": str(library.media_root(settings)),
        "made_at": utc_now(),
        "cost_inr": 0.0,
    }


def _blank_report(
    *,
    item_id: str,
    project_id: str,
    format_id: str,
    renderer: Mapping[str, Any],
    settings: Any,
    blocked_reason: str,
    scale: float,
    can_draw: bool = False,
) -> dict[str, Any]:
    """A board that cannot be drawn still gets a report with the same keys, so callers never branch on shape."""
    return {
        "kind": "frames-plan",
        "applied": False,
        "item_id": item_id,
        "project_id": project_id,
        "format_id": format_id,
        "title": "",
        "blocked": True,
        "canvas": list(FALLBACK_CANVAS),
        "scale": scale,
        "frames": [],
        "frame_count": 0,
        "planned": 0,
        "empty": 0,
        "failed": 0,
        "ready": 0,
        "deferred": 0,
        "not_attempted": 0,
        "not_requested": 0,
        "bytes": 0,
        "complete": False,
        "stopped_at": {},
        "renderer": dict(renderer),
        "can_draw": bool(can_draw),
        "warnings": ["the storyboard is blocked, so there is nothing to draw: " + blocked_reason],
        "media_root": str(library.media_root(settings)),
        "made_at": utc_now(),
        "cost_inr": 0.0,
    }


# --------------------------------------------------------------------------
# the real thing
# --------------------------------------------------------------------------


def draw(
    conn: Any,
    board: Mapping[str, Any],
    *,
    piece: Mapping[str, Any] | None = None,
    settings: Any = None,
    positions: Sequence[int] | None = None,
    palette_name: str = DEFAULT_PALETTE,
    brand: str = templates.WORDMARK,
    scale: float = DEFAULT_SCALE,
    screenshot: Callable[..., bytes] | None = None,
    timeout_ms: int = 15000,
    apply: bool = True,
    now: str = "",
) -> dict[str, Any]:
    """Draw the planned frames and register each PNG as an addressed ``scene`` asset.

    ``apply=False`` returns the plan with its target paths and starts no browser — a dry run must not be
    able to touch the disk. ``positions`` limits the batch to the scenes someone is fixing, which on this
    machine is the difference between a six-second job and a forty-second one.

    The loop stops at the first frame that does not come out ready, and the ones after it are reported as
    ``not_attempted`` with the reason the batch stopped. Each row is filed by :func:`register_asset` as
    its PNG lands, so a batch that stops halfway leaves the frames it really drew behind it — a file on
    disk with no row would be the library reporting an asset it does not know about.
    """
    report = plan(
        board,
        piece=piece,
        settings=settings,
        palette_name=palette_name,
        brand=brand,
        scale=scale,
    )
    report["kind"] = "frames"
    report["applied"] = bool(apply)
    stamp = str(now or "").strip() or utc_now()
    wanted = {int(str(value)) for value in positions or [] if str(value).strip()}
    frames = report["frames"]
    stopped: Mapping[str, Any] = {}

    for frame in frames:
        frame.setdefault("asset", None)
        frame.setdefault("bytes", 0)
        if not apply:
            continue
        if frame["status"] in ("empty", "failed"):
            continue
        if wanted and frame["position"] not in wanted:
            frame["status"] = "not_requested"
            continue
        if stopped:
            frame["status"] = "not_attempted"
            frame["error"] = (
                f"not attempted: the batch stopped at scene {stopped['position']}"
                f" ({stopped['status']})"
            )
            continue
        if not frame["path"]:
            frame.update({"status": "failed", "error": "no media address for this item"})
            stopped = frame
            continue
        outcome = drawing.render_svg(
            frame["svg"],
            Path(frame["path"]),
            width=int(frame["canvas"][0]),
            height=int(frame["canvas"][1]),
            scale=scale,
            settings=settings,
            screenshot=screenshot,
            timeout_ms=timeout_ms,
        )
        frame["engine"] = outcome.engine
        frame["seconds"] = outcome.seconds
        frame["status"] = outcome.status
        frame["error"] = "" if outcome.ok else outcome.detail
        asset = library.register_asset(
            conn,
            Path(frame["path"]),
            item_id=report["item_id"],
            role="scene",
            asset_id=frame["asset_id"],
            provider="local-graphics",
            provider_state=outcome.status,
            model=frame["template"],
            licence=LOCAL_LICENCE,
            status=outcome.status,
            error=frame["error"],
            rights_reviewed=False,
            allow_missing=not outcome.ok,
            detail={
                "template": frame["template"],
                "palette": frame["palette"],
                "used": frame["used"],
                "omitted": frame["omitted"],
                "fit": frame["fit"],
                "alt": frame["alt"],
                "engine": outcome.engine,
                "seconds": outcome.seconds,
                "scale": float(scale) or 1.0,
                "placement": frame.get("placement") or {},
                "position": frame["position"],
                "scene_kind": frame["kind"],
                "source_field": frame["source_field"],
                "start_seconds": frame["start_seconds"],
                "duration_seconds": frame["duration_seconds"],
                "timing_basis": frame["timing_basis"],
                "project_id": report["project_id"],
                "format_id": report["format_id"],
            },
            settings=settings,
            now=stamp,
        )
        frame["asset"] = {
            "asset_id": asset["asset_id"],
            "path": asset["path"],
            "kind": asset["kind"],
            "bytes": asset["bytes"],
            "width": asset["width"],
            "height": asset["height"],
            "sha256": asset["sha256"],
            "status": asset["status"],
            "selected": bool(asset["selected"]),
        }
        frame["path"] = asset["path"]
        frame["bytes"] = int(asset["bytes"] or 0)
        if not outcome.ok:
            stopped = frame

    expected = [frame for frame in frames if frame["status"] != "not_requested"]
    drawable = [frame for frame in expected if frame["status"] != "empty"]
    report["stopped_at"] = (
        {
            "position": stopped["position"],
            "status": stopped["status"],
            "detail": stopped.get("error", ""),
        }
        if stopped
        else {}
    )
    report["ready"] = sum(1 for frame in frames if frame["status"] == drawing.STATUS_READY)
    report["deferred"] = sum(1 for frame in frames if frame["status"] == drawing.STATUS_DEFERRED)
    report["failed"] = sum(1 for frame in frames if frame["status"] in UNUSABLE_STATUSES)
    report["not_attempted"] = sum(1 for frame in frames if frame["status"] == "not_attempted")
    report["not_requested"] = sum(1 for frame in frames if frame["status"] == "not_requested")
    report["planned"] = sum(1 for frame in frames if frame["status"] == "planned")
    report["bytes"] = sum(int(frame.get("bytes") or 0) for frame in frames)
    report["total_seconds"] = round(
        sum(float(frame.get("duration_seconds") or 0.0) for frame in drawable), 2
    )
    report["complete"] = bool(drawable) and report["ready"] == len(drawable)
    report["made_at"] = stamp
    report["cost_inr"] = 0.0
    return report


# --------------------------------------------------------------------------
# the preview an owner watches before anything is encoded
# --------------------------------------------------------------------------


PREVIEW_CSS = """
:root{--bg:#0b1f3a;--surface:#123159;--ink:#f5f7fa;--muted:#a9b8cc;--accent:#e0b64a}
*{box-sizing:border-box}
body{margin:0;background:#071628;color:var(--ink);font:16px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
header{padding:16px 22px;border-bottom:1px solid var(--surface);display:flex;flex-wrap:wrap;gap:6px 18px;align-items:baseline}
h1{font-size:19px;margin:0;font-weight:650}
.meta{color:var(--muted);font-size:13px}
.state{margin-left:auto;font-size:13px;color:var(--accent)}
main{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:20px;padding:20px;align-items:start}
.stage{position:relative;width:100%;background:var(--bg);border-radius:14px;overflow:hidden}
.frame{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
.frame img{display:block;max-width:100%;max-height:100%;object-fit:contain}
.missing{padding:34px;text-align:center;color:var(--muted);max-width:62ch}
.missing b{display:block;color:var(--ink);font-size:17px;margin-bottom:8px}
.caption{position:absolute;left:0;right:0;bottom:0;padding:16px 18px 18px;font-size:clamp(13px,1.6vw,20px);
 background:linear-gradient(to top,rgba(4,12,22,.94),rgba(4,12,22,0));text-shadow:0 1px 3px #000;min-height:2.2em}
.badge{position:absolute;top:12px;left:12px;background:rgba(4,12,22,.74);color:var(--muted);font-size:12px;
 padding:5px 10px;border-radius:999px;letter-spacing:.03em}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:14px 0 4px}
button{background:var(--surface);color:var(--ink);border:1px solid #1d4478;border-radius:9px;padding:8px 14px;font-size:14px;cursor:pointer}
button:hover{border-color:var(--accent)}
button[aria-pressed=true]{background:var(--accent);color:#071628;border-color:var(--accent);font-weight:600}
.time{font-variant-numeric:tabular-nums;color:var(--muted);font-size:14px;min-width:118px}
.bar{display:flex;gap:2px;margin:12px 0 0}
.bar span{height:6px;background:var(--surface);border-radius:3px;flex:0 0 auto}
.bar span.on{background:var(--accent)}
ol{list-style:none;margin:0;padding:0;max-height:74vh;overflow:auto;border:1px solid var(--surface);border-radius:12px}
li{padding:10px 12px;border-bottom:1px solid var(--surface);cursor:pointer;font-size:13px}
li:last-child{border-bottom:0}
li:hover{background:#0e2745}
li.current{background:#123159}
li .t{color:var(--accent);font-variant-numeric:tabular-nums}
li .k{color:var(--muted)}
li .s{font-size:11px;padding:2px 7px;border-radius:999px;background:#071628;color:var(--muted);margin-left:6px}
li .s.ready{color:#8fe3a8}
li .s.bad{color:#ffb3a7}
li .x{display:block;color:var(--muted);margin-top:4px;font-size:12px}
footer{padding:16px 22px 26px;border-top:1px solid var(--surface);color:var(--muted);font-size:13px}
footer ul{margin:8px 0 0;padding-left:18px}
footer li.honest{color:var(--accent)}
@media (max-width:980px){main{grid-template-columns:1fr}ol{max-height:none}}
"""

PREVIEW_JS = """
const board = JSON.parse(document.getElementById('storyboard-data').textContent);
const scenes = board.scenes;
const total = board.total_seconds || 1;
let index = 0, playing = false, anchor = 0, timer = null;

const holder = document.getElementById('frame');
const caption = document.getElementById('caption');
const badge = document.getElementById('badge');
const readout = document.getElementById('time');
const bar = document.getElementById('bar');
const play = document.getElementById('play');
const items = Array.from(document.querySelectorAll('#scenes li'));

scenes.forEach(s => {
  const seg = document.createElement('span');
  seg.style.width = (100 * s.duration_seconds / total) + '%';
  bar.appendChild(seg);
});

function clock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
}

function show(i) {
  if (!scenes.length) { return; }
  index = Math.max(0, Math.min(scenes.length - 1, i));
  const s = scenes[index];
  holder.innerHTML = '';
  if (s.path) {
    const img = document.createElement('img');
    img.src = s.path;
    img.alt = s.alt || ('scene ' + s.position);
    holder.appendChild(img);
  } else {
    const note = document.createElement('div');
    note.className = 'missing';
    const head = document.createElement('b');
    head.textContent = 'Scene ' + s.position + ' has no picture';
    const why = document.createElement('span');
    why.textContent = s.error;
    note.appendChild(head); note.appendChild(why);
    holder.appendChild(note);
  }
  caption.textContent = s.caption || '';
  badge.textContent = (index + 1) + ' / ' + scenes.length + ' · ' + s.kind
    + (s.parts > 1 ? ' · part ' + s.part + ' of ' + s.parts : '') + ' · ' + s.timing_basis;
  readout.textContent = clock(s.start_seconds) + ' / ' + clock(total);
  items.forEach((li, n) => li.classList.toggle('current', n === index));
  Array.from(bar.children).forEach((seg, n) => seg.classList.toggle('on', n <= index));
}

function elapsed() { return (performance.now() - anchor) / 1000; }

function tick() {
  let at = 0;
  for (let i = 0; i < scenes.length; i++) {
    at += scenes[i].duration_seconds;
    if (elapsed() < at) { if (i !== index) show(i); return; }
  }
  pause();
  show(scenes.length - 1);
}

function playFilm() {
  if (!scenes.length) { return; }
  if (index >= scenes.length - 1 && elapsed() >= total) { seek(0); show(0); }
  playing = true;
  play.setAttribute('aria-pressed', 'true');
  play.textContent = 'Pause';
  timer = setInterval(tick, 100);
}

function pause() {
  playing = false;
  clearInterval(timer);
  play.setAttribute('aria-pressed', 'false');
  play.textContent = 'Play';
}

function stepTo(i) { pause(); seek(i); show(i); }

// The player's clock is wall time since ``anchor``, so a hand move has to move the anchor with it.
// Without this, an owner who steps to scene 6, reads the caption, then presses Play is thrown forward to
// wherever the page's own clock reached while they were reading — the preview would disagree with itself.
function seek(i) {
  const s = scenes[Math.max(0, Math.min(scenes.length - 1, i))];
  anchor = performance.now() - ((s ? s.start_seconds : 0) * 1000);
}

function restart() { stepTo(0); }

play.addEventListener('click', () => playing ? pause() : playFilm());
document.getElementById('restart').addEventListener('click', restart);
document.getElementById('prev').addEventListener('click', () => stepTo(index - 1));
document.getElementById('next').addEventListener('click', () => stepTo(index + 1));
items.forEach((li, n) => li.addEventListener('click', () => stepTo(n)));
document.addEventListener('keydown', e => {
  if (e.code === 'Space') { e.preventDefault(); playing ? pause() : playFilm(); }
  if (e.code === 'ArrowRight') { stepTo(index + 1); }
  if (e.code === 'ArrowLeft') { stepTo(index - 1); }
});
seek(0);
show(0);
"""


def preview_document(
    report: Mapping[str, Any],
    *,
    board: Mapping[str, Any] | None = None,
    base_dir: Path | str = ".",
    title: str = "",
) -> str:
    """The HTML: this film's frames in order, played on the board's own timings.

    Image sources are relative to ``base_dir`` so the page works from a file:// URL with no server and no
    plugin. A scene with no picture is shown as a named hole rather than a black rectangle, and the page
    states that there is no audio and that the timings are the storyboard's estimate — the preview is an
    edit check, and it says so on screen.
    """
    board = dict(board or {})
    frames = list(report.get("frames") or [])
    root = Path(str(base_dir or "."))
    scenes: list[dict[str, Any]] = []
    for frame in frames:
        target = Path(str(frame.get("path") or ""))
        src = ""
        if frame.get("status") == drawing.STATUS_READY and str(frame.get("path") or "") and target.is_file():
            try:
                src = os.path.relpath(target, root).replace(os.sep, "/")
            except ValueError:  # another drive: an absolute path still opens from a file:// page
                src = str(target).replace(os.sep, "/")
        scenes.append(
            {
                "position": int(frame.get("position") or len(scenes) + 1),
                "kind": str(frame.get("kind") or ""),
                "part": int(frame.get("part") or 1),
                "parts": int(frame.get("parts") or 1),
                "start_seconds": float(frame.get("start_seconds") or 0.0),
                "duration_seconds": float(frame.get("duration_seconds") or 0.0),
                "timing_basis": str(frame.get("timing_basis") or "estimated speaking rate"),
                "caption": str(frame.get("caption") or ""),
                "alt": str(frame.get("alt") or ""),
                "path": src,
                "status": str(frame.get("status") or "planned"),
                # A scene that produced a file has nothing to complain about. Leaving the default label
                # on it would write "this scene was not drawn" into the payload of ten drawn frames.
                "error": _text(frame.get("error") or ("" if src else "this scene was not drawn"), 200),
            }
        )
    total = round(sum(item["duration_seconds"] for item in scenes), 2)
    drawn = sum(1 for item in scenes if item["path"])
    canvas = [int(v) for v in (report.get("canvas") or []) if str(v).strip().isdigit()]
    if len(canvas) != 2:
        canvas = list(FALLBACK_CANVAS)
    fmt = dict(board.get("format") or {})
    aspect = _text(fmt.get("aspect"), 20)
    heading = _text(title or report.get("title") or board.get("title"), 200) or "Storyboard preview"
    rows: list[str] = []
    for item in scenes:
        label = "drawn" if item["path"] else (_text(item["status"], 24) or "no picture")
        kind = "ready" if item["path"] else "bad"
        rows.append(
            "<li>"
            f'<span class="t">{_mmss(item["start_seconds"])}</span> · <b>{item["position"]}</b> '
            f'<span class="k">{html.escape(item["kind"])}'
            + (f' · part {item["part"]}/{item["parts"]}' if item["parts"] > 1 else "")
            + f' · {item["duration_seconds"]:g}s</span>'
            f'<span class="s {kind}">{html.escape(label)}</span>'
            f'<span class="x">{html.escape(item["caption"][:110])}</span>'
            + ("" if item["path"] else f'<span class="x">{html.escape(item["error"][:110])}</span>')
            + "</li>"
        )
    notes = [
        (
            f"{len(scenes) - drawn} of {len(scenes)} scenes have no picture yet."
            if drawn != len(scenes)
            else f"all {len(scenes)} scenes have pictures on disk."
        ),
        "There is no audio in this page. Timings are the storyboard's estimate from a speaking rate of"
        f" {board.get('pace_wpm', storyboard.DEFAULT_PACE_WPM)} words per minute; the narration file sets"
        " the real lengths once it is recorded, and assembly uses those.",
        "Nothing here was uploaded or paid for: these files were drawn by this machine's own browser."
        f" Cost ₹{float(report.get('cost_inr') or 0.0):.2f}.",
    ]
    warnings = [
        _text(item, 400)
        for item in (list(report.get("warnings") or []) + list(board.get("warnings") or []))
    ]
    seen: set[str] = set()
    unique_warnings = [
        note for note in warnings if note and not (note in seen or seen.add(note))
    ]
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(heading)}</title>"
        f"<style>{PREVIEW_CSS}</style></head><body>"
        "<header><h1>" + html.escape(heading) + "</h1>"
        '<div class="meta">'
        + html.escape(f"{report.get('format_id') or ''}"[:40])
        + (f" · {html.escape(aspect)}" if aspect else "")
        + f" · {canvas[0]}×{canvas[1]} · {len(scenes)} scenes · {_mmss(total)}</div>"
        f'<div class="state">{drawn}/{len(scenes)} frames drawn · ₹0.00</div></header>'
        "<main><div>"
        f'<div class="stage" style="aspect-ratio:{max(1, canvas[0])}/{max(1, canvas[1])}">'
        '<div class="frame" id="frame"></div>'
        '<div class="badge" id="badge"></div>'
        '<div class="caption" id="caption"></div></div>'
        '<div class="bar" id="bar"></div>'
        '<div class="controls">'
        '<button id="play" aria-pressed="false" type="button">Play</button>'
        '<button id="restart" type="button">Restart</button>'
        '<button id="prev" type="button">Previous scene</button>'
        '<button id="next" type="button">Next scene</button>'
        '<span class="time" id="time"></span></div>'
        '<p class="meta">Space plays and pauses · ← → step between scenes · click a scene to jump to its'
        " start</p></div>"
        '<ol id="scenes">' + "".join(rows) + "</ol></main>"
        "<footer><b>What this is, before it becomes a video</b><ul>"
        + "".join(f"<li>{html.escape(note)}</li>" for note in notes)
        + "".join(f'<li class="honest">{html.escape(note)}</li>' for note in unique_warnings)
        + "</ul></footer>"
        '<script type="application/json" id="storyboard-data">'
        + _json({"scenes": scenes, "total_seconds": total})
        + "</script>"
        f"<script>{PREVIEW_JS}</script></body></html>"
    )


def _mmss(seconds: float) -> str:
    whole = max(0, int(round(float(seconds or 0.0))))
    return f"{whole // 60:02d}:{whole % 60:02d}"


def _json(payload: Mapping[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    # A "</" inside JSON data would close the <script> element early and break the page silently.
    return text.replace("</", "<\\/")


def default_preview_path(project_id: str, *, settings: Any = None) -> Path:
    """``data/reports/video/<project_id>/preview.html``.

    A preview is a working artifact, not a library asset: putting it under the media root would make the
    media library report an HTML file as untracked, and registering it would claim a kind the library
    does not describe.
    """
    base = Path(str(getattr(settings, "reports_root", "") or "").strip() or "data/reports")
    return base / "video" / _safe(project_id or "unassigned") / "preview.html"


def preview(
    report: Mapping[str, Any],
    *,
    board: Mapping[str, Any] | None = None,
    path: Path | str = "",
    settings: Any = None,
    title: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Write ``preview.html`` and report what it shows. Nothing is claimed about a file it did not write."""
    project_id = _text(report.get("project_id"), 80) or _text(
        dict(board or {}).get("project_id"), 80
    )
    target = Path(str(path or "").strip() or str(default_preview_path(project_id, settings=settings)))
    document = preview_document(report, board=board, base_dir=target.parent, title=title)
    frames = list(report.get("frames") or [])
    shown = sum(
        1
        for frame in frames
        if frame.get("status") == drawing.STATUS_READY
        and str(frame.get("path") or "")
        and Path(str(frame["path"])).is_file()
    )
    out: dict[str, Any] = {
        "kind": "preview",
        "path": str(target),
        "written": False,
        "bytes": len(document.encode("utf-8")),
        "scenes": len(frames),
        "shown": shown,
        "missing": len(frames) - shown,
        "item_id": _text(report.get("item_id"), 80),
        "project_id": project_id or "unassigned",
        "canvas": list(report.get("canvas") or []),
        "made_at": utc_now(),
        "cost_inr": 0.0,
    }
    if not apply:
        out["detail"] = "not written: apply=False composed and measured the page only"
        return out
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_text(document, encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        out["error"] = f"could not write {target}: {exc}"
        return out
    out["written"] = True
    out["bytes"] = target.stat().st_size
    out["detail"] = f"{shown} of {len(frames)} scenes have a picture; open the file to watch the edit"
    return out


def render_markdown(report: Mapping[str, Any]) -> str:
    """The frames answer as readable text: one line per scene, and the reason when there is no line."""
    renderer = dict(report.get("renderer") or {})
    frames = list(report.get("frames") or [])
    if renderer.get("available"):
        engine = f"**{renderer.get('engine') or 'local'}** at {renderer.get('browser_exe') or '—'}"
    else:
        engine = str(renderer.get("reason") or "unavailable")
    lines = ["# Scene frames", ""]
    lines.append(f"item: {report.get('item_id') or '—'} · project: {report.get('project_id') or '—'}")
    canvas = "×".join(str(value) for value in (report.get("canvas") or []))
    lines.append(f"format: {report.get('format_id') or '—'} · canvas: {canvas or '—'}")
    lines.append(f"renderer: {engine}")
    lines.append(f"applied: {'yes' if report.get('applied') else 'no (dry run)'}")
    lines.append(
        f"frames: {len(frames)} · {report.get('ready', 0)} drawn · {report.get('failed', 0)} failed ·"
        f" {report.get('not_attempted', 0)} not attempted · {report.get('empty', 0)} nothing to show"
    )
    lines.append(f"bytes on disk: {int(report.get('bytes') or 0)}")
    lines.append(f"cost: ₹{float(report.get('cost_inr') or 0.0):.2f}")
    lines.append("")
    for frame in frames:
        mark = {
            drawing.STATUS_READY: "drawn",
            "planned": "planned",
            "empty": "nothing to show",
            "not_attempted": "not attempted",
            "not_requested": "not requested",
        }.get(str(frame.get("status") or ""), str(frame.get("status") or ""))
        lines.append(
            f"- {frame.get('position')}. {frame.get('start_seconds')}s ·"
            f" {frame.get('duration_seconds')}s · {frame.get('kind')}"
            f" · `{frame.get('template')}` ({_part(frame)}) → {mark}"
        )
        if frame.get("caption"):
            lines.append(f"  - spoken: {str(frame['caption'])[:180]}")
        if frame.get("path") and frame.get("status") == drawing.STATUS_READY:
            lines.append(f"  - file: {frame['path']} ({frame.get('bytes', 0)} B)")
        if frame.get("degraded"):
            lines.append(f"  - drawn as `{frame.get('template')}` instead: {frame['degraded']}")
        if frame.get("omitted"):
            lines.append(
                f"  - the card had no room for: {', '.join(str(item) for item in frame['omitted'])}"
            )
        if frame.get("error"):
            lines.append(f"  - {frame['error']}")
    stopped = dict(report.get("stopped_at") or {})
    if stopped:
        lines += [
            "",
            f"The batch stopped at scene {stopped.get('position')} ({stopped.get('status')}):"
            f" {stopped.get('detail')}",
        ]
    notes = [str(item) for item in (report.get("warnings") or [])]
    if notes:
        lines += ["", "## Notes"] + [f"- {note}" for note in notes]
    return "\n".join(lines)


def _part(frame: Mapping[str, Any]) -> str:
    parts = int(frame.get("parts") or 1)
    part = int(frame.get("part") or 1)
    return f"part {part} of {parts}" if parts > 1 else "whole"


__all__ = [
    "BODY_MIN_WORDS",
    "DEFAULT_PALETTE",
    "DEFAULT_SCALE",
    "FALLBACK_CANVAS",
    "FRAME_STATUSES",
    "FramesError",
    "HEDGED_QUANTITY",
    "KIND_TEMPLATES",
    "UNUSABLE_STATUSES",
    "body_for_scene",
    "canvas_for_scene",
    "chart_rows",
    "default_preview_path",
    "drawing_for_scene",
    "draw",
    "format_template",
    "frame_document",
    "kicker_for_scene",
    "palette",
    "plan",
    "place",
    "preview",
    "preview_document",
    "render_markdown",
    "slots_for_scene",
    "template_for_scene",
]
