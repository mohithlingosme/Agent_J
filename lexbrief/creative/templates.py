"""Deterministic SVG cards: typography and geometry, nothing invented.

This module composes an image as text. It opens no file, starts no browser, reads no environment and
calls no provider — :func:`lexbrief.creative.render` is what turns one of these documents into a PNG.
Keeping the two apart is what makes the layout testable: a card's geometry is asserted from the SVG
string, in milliseconds, without a renderer on the machine.

Three rules shape every template here.

**Nothing is made up.** A slot whose text was not supplied is left out, not filled with lorem ipsum,
a stock shape or a fake logo. A chart whose numbers are empty returns ``None`` rather than drawing
axes around nothing. If a headline had to be shortened to fit, the record says so.

**Fitting is measured and reported.** Text wraps to a character budget per line and a maximum number
of lines, chosen from a font ladder; whatever cannot fit is truncated with an ellipsis and flagged in
``fit`` so a caller can raise the card's aspect or shorten the copy instead of silently shipping a
cut-off headline.

**The drawing is offline and free.** Font families are ones Windows actually has, colours are in the
palette below, and there is no external image, web font or network reference in the output. ₹0, and
no account.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

# --------------------------------------------------------------------------
# palettes
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Palette:
    """Six colours, because an editorial card needs about that many decisions."""

    name: str
    background: str
    surface: str
    ink: str
    muted: str
    accent: str
    rule: str

    def as_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "background": self.background,
            "surface": self.surface,
            "ink": self.ink,
            "muted": self.muted,
            "accent": self.accent,
            "rule": self.rule,
        }


INK = Palette("ink", "#0b1f3a", "#123159", "#f5f7fa", "#a9b8cc", "#e0b64a", "#e0b64a")
PAPER = Palette("paper", "#f5f2ea", "#e8e2d4", "#14202f", "#5d6470", "#0b5d3b", "#0b5d3b")
SLATE = Palette("slate", "#15181c", "#232830", "#f2f4f7", "#9aa4b1", "#5ec8c8", "#5ec8c8")

PALETTES: dict[str, Palette] = {p.name: p for p in (INK, PAPER, SLATE)}
DEFAULT_PALETTE = "ink"

# Windows ships all three; a card must not depend on a font this machine does not have.
SERIF = "Georgia, 'Times New Roman', serif"
SANS = "'Segoe UI', 'Segoe UI Variable', Arial, Helvetica, sans-serif"
MONO = "'Cascadia Mono', Consolas, 'Courier New', monospace"

WORDMARK = "MOHITH'S BRIEF"

# --------------------------------------------------------------------------
# templates
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Template:
    """One card shape, and what it needs from the piece to be worth drawing."""

    id: str
    label: str
    width: int
    height: int
    purpose: str
    # Which supplied fields this template draws, so a caller can see why a card came out sparse.
    slots: tuple[str, ...]
    # The safe box: text stays inside this margin on every side.
    margin: int
    headline_ladder: tuple[int, ...]
    headline_lines: int
    body_lines: int = 6
    kicker: bool = True

    @property
    def aspect(self) -> str:
        return f"{self.width}x{self.height}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "width": self.width,
            "height": self.height,
            "purpose": self.purpose,
            "slots": list(self.slots),
            "margin": self.margin,
            "headline_lines": self.headline_lines,
            "body_lines": self.body_lines,
        }


TEMPLATES: tuple[Template, ...] = (
    Template(
        id="square",
        label="Headline square",
        width=1080,
        height=1080,
        purpose="Instagram feed, LinkedIn, any 1:1 slot",
        slots=("kicker", "headline", "body", "footer"),
        margin=92,
        headline_ladder=(96, 84, 72, 62, 54),
        headline_lines=4,
        body_lines=5,
    ),
    Template(
        id="quote",
        label="Quote square",
        width=1080,
        height=1080,
        purpose="A finding or a line of judgment, attributed, nothing else on the card",
        slots=("quote", "attribution", "footer"),
        margin=104,
        headline_ladder=(78, 68, 58, 50, 44),
        headline_lines=6,
        body_lines=0,
        kicker=False,
    ),
    Template(
        id="story",
        label="Story vertical",
        width=1080,
        height=1920,
        purpose="Instagram and WhatsApp status, reels cover, any 9:16 slot",
        slots=("kicker", "headline", "body", "footer"),
        margin=88,
        headline_ladder=(104, 92, 80, 70),
        headline_lines=5,
        body_lines=8,
    ),
    Template(
        id="wide",
        label="Wide banner",
        width=1280,
        height=720,
        purpose="YouTube thumbnail background, blog header, embedded player art",
        slots=("kicker", "headline", "body", "footer"),
        margin=72,
        headline_ladder=(84, 72, 62, 54, 46),
        headline_lines=3,
        body_lines=3,
    ),
    Template(
        id="chart",
        label="Number chart",
        width=1080,
        height=1080,
        purpose="Bar chart from figures the piece actually states",
        slots=("kicker", "headline", "numbers", "footnote"),
        margin=92,
        headline_ladder=(66, 58, 50),
        headline_lines=2,
        body_lines=0,
    ),
)

BY_ID = {t.id: t for t in TEMPLATES}
DEFAULT_TEMPLATE = "square"


class TemplateError(ValueError):
    """The card cannot be drawn as asked — a bad name, or nothing to draw."""


def template(name: str = "") -> Template:
    key = str(name or DEFAULT_TEMPLATE).strip().lower()
    try:
        return BY_ID[key]
    except KeyError:
        raise TemplateError(
            f"unknown template {name!r}; choose from "
            + ", ".join(sorted(BY_ID))
        ) from None


# --------------------------------------------------------------------------
# text fitting
# --------------------------------------------------------------------------

_WHITESPACE = re.compile(r"\s+")
# Average glyph width as a fraction of the font size for the families above. Not a measurement of
# the rendered pixels — the renderer decides those — but a stable proxy, which is what a layout
# computed offline needs. Documented as a proxy wherever the budget is reported.
_AVG_GLYPH = 0.52

#: Below this fraction of the line, a headline's last line reads as a mistake rather than a break, and
#: :func:`fit_headline` tries the next rung of the size ladder. See :func:`_is_widow`.
_WIDOW_RATIO = 0.28


def clean(value: object) -> str:
    return _WHITESPACE.sub(" ", str(value or "")).strip()


def escape(value: object) -> str:
    """XML-escape for text content. A headline with `&` or `<` is still a headline."""
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def chars_per_line(width: float, size: float) -> int:
    """How many average glyphs fit on a line of ``width`` at ``size``."""
    if width <= 0 or size <= 0:
        return 0
    return max(1, int(width / (size * _AVG_GLYPH)))


def wrap(text: str, width: int) -> list[str]:
    """Greedy word wrap at ``width`` characters.

    Greedy rather than optimal: it is deterministic, it never breaks a word that fits elsewhere, and
    a long unbreakable token (a case number, a URL) goes on its own line rather than being hyphenated
    into a different string. Rewriting a citation to make typography work is not this module's job.
    """
    limit = max(1, int(width))
    words = clean(text).split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        if not word:
            continue
        candidate = f"{current} {word}".strip()
        if len(candidate) <= limit or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
        while len(current) > limit and len(current.split(" ", 1)) == 1:
            lines.append(current[:limit])
            current = current[limit:]
    if current:
        lines.append(current)
    return lines


def fit_text(
    text: object, *, size: float, width: float, max_lines: int
) -> tuple[list[str], bool]:
    """Wrap ``text`` into at most ``max_lines`` lines at ``size``.

    Returns the lines and whether anything was dropped. The flag is the point: a card that shortened
    the headline says so in its ``fit`` record instead of leaving the owner to notice on Instagram.
    """
    body = clean(text)
    if not body or max_lines <= 0:
        return [], False
    lines = wrap(body, chars_per_line(width, size))
    if len(lines) <= max_lines:
        return lines, False
    kept = lines[:max_lines]
    remainder = " ".join(lines[max_lines:]).strip()
    if remainder:
        trimmed = kept[-1].rstrip(" ,;:.")
        kept[-1] = f"{trimmed}…"
    return kept, True


def _is_widow(lines: Sequence[str], size: float, width: float) -> bool:
    """Whether the last line is too short to read as a deliberate break."""
    if len(lines) < 2:
        return False
    capacity = chars_per_line(width, size)
    return bool(capacity) and len(lines[-1]) < capacity * _WIDOW_RATIO


def fit_headline(
    text: object, *, width: float, ladder: Sequence[int], max_lines: int
) -> tuple[int, list[str], bool]:
    """The largest size on the ladder the headline fits at, with its lines and truncation flag."""
    body = clean(text)
    if not body:
        return int(ladder[-1]), [], False
    for index, size in enumerate(ladder):
        lines, truncated = fit_text(body, size=float(size), width=width, max_lines=max_lines)
        if truncated:
            continue
        # "Stay applications disposed / of" is the size above the one that fits. Stepping down costs
        # nothing here — the words are unchanged and neither option truncates — and a two-character
        # last line is the first thing a reader notices on a card meant to be read at a glance.
        if _is_widow(lines, size, width) and index + 1 < len(ladder):
            smaller = int(ladder[index + 1])
            tight, still_truncated = fit_text(
                body, size=float(smaller), width=width, max_lines=max_lines
            )
            if not still_truncated and len(tight) <= len(lines):
                return smaller, tight, False
        return int(size), lines, False
    size = int(ladder[-1])
    lines, truncated = fit_text(body, size=float(size), width=width, max_lines=max_lines)
    return size, lines, truncated


# --------------------------------------------------------------------------
# the card
# --------------------------------------------------------------------------


@dataclass
class Card:
    """A drawn card: the SVG, and an honest account of what it had to do to fit."""

    template: str
    width: int
    height: int
    svg: str
    palette: str
    used: list[str] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    fit: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "template": self.template,
            "width": self.width,
            "height": self.height,
            "palette": self.palette,
            "used": list(self.used),
            "omitted": list(self.omitted),
            "fit": dict(self.fit),
            "bytes": len(self.svg.encode("utf-8")),
        }


def _text(
    x: float,
    y: float,
    lines: Sequence[str],
    *,
    size: float,
    fill: str,
    family: str,
    anchor: str = "start",
    line_spacing: float = 1.18,
    weight: str = "normal",
    letter_spacing: float = 0.0,
    opacity: float = 1.0,
) -> str:
    if not lines:
        return ""
    tracking = f' letter-spacing="{letter_spacing:g}"' if letter_spacing else ""
    head = (
        f'<text x="{x:g}" y="{y:g}" font-family="{family}" font-size="{size:g}"'
        f' fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"'
        f' opacity="{opacity:g}"{tracking} xml:space="preserve">'
    )
    spans = "".join(
        f'<tspan x="{x:g}" dy="{0 if i == 0 else size * line_spacing:g}">{escape(line)}</tspan>'
        for i, line in enumerate(lines)
    )
    return f"{head}{spans}</text>"


def _rule(x: float, y: float, width: float, colour: str, thickness: float = 6.0) -> str:
    return (
        f'<rect x="{x:g}" y="{y:g}" width="{width:g}" height="{thickness:g}" fill="{colour}"/>'
    )


def card(
    values: Mapping[str, Any] | None = None,
    *,
    template_name: str = DEFAULT_TEMPLATE,
    palette: str = DEFAULT_PALETTE,
    brand: str = WORDMARK,
) -> Card:
    """Draw one card from the fields a piece actually has.

    ``values`` keys are the template's slots — ``kicker``, ``headline``, ``body``, ``quote``,
    ``attribution``, ``footer``, ``numbers``, ``footnote``. Anything absent is omitted and named in
    :attr:`Card.omitted`; nothing here substitutes a placeholder for a missing field.
    """
    tpl = template(template_name)
    pal = PALETTES.get(str(palette or DEFAULT_PALETTE).strip().lower(), INK)
    # Whitespace is normalised on the text slots. ``numbers`` is a list of pairs and must stay a list:
    # running it through ``clean`` would stringify the bars into a sentence no chart can be drawn from.
    data = {
        key: (clean(value) if isinstance(value, str) else value)
        for key, value in dict(values or {}).items()
    }
    inner = tpl.width - 2 * tpl.margin
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{tpl.width}" height="{tpl.height}"'
        f' viewBox="0 0 {tpl.width} {tpl.height}" role="img">',
        f'<rect width="{tpl.width}" height="{tpl.height}" fill="{pal.background}"/>',
        f'<rect x="0" y="0" width="{tpl.width}" height="{tpl.height}" fill="none"'
        f' stroke="{pal.surface}" stroke-width="2"/>',
    ]
    used: list[str] = []
    omitted: list[str] = []
    fit: dict[str, Any] = {}

    # The wordmark sits in the margin, not the content box: it is furniture, not a claim about the
    # story. Omitting it entirely is allowed (brand=""), which is what a bare asset needs.
    mark = clean(brand)
    if mark:
        parts.append(
            _text(
                tpl.margin,
                tpl.margin * 0.72,
                [mark],
                size=26,
                fill=pal.accent,
                family=SANS,
                weight="600",
                letter_spacing=3.0,
            )
        )

    if tpl.id == "chart":
        # Dispatched before the footer band is drawn, because the chart card has no footer band: it
        # puts the same text under its own footnote line. Drawing and then discarding the band here
        # would leave ``used`` claiming a slot the returned SVG does not contain.
        return _chart_card(data, tpl, pal, mark, used, omitted, fit)

    body_bottom = tpl.height - tpl.margin * 0.9
    footer = data.get("footer", "")
    if footer:
        used.append("footer")
        parts.append(
            _text(
                tpl.margin,
                body_bottom,
                wrap(footer, chars_per_line(inner, 30))[:2],
                size=30,
                fill=pal.muted,
                family=SANS,
            )
        )
    else:
        omitted.append("footer")

    if tpl.id == "quote":
        quote = data.get("quote", "") or data.get("headline", "")
        if not quote:
            raise TemplateError(
                "the quote card needs something to quote; it will not draw empty quotation marks"
            )
        used.append("quote")
        size, lines, truncated = fit_headline(
            f"\u201c{quote}\u201d",
            width=inner - 60,
            ladder=tpl.headline_ladder,
            max_lines=tpl.headline_lines,
        )
        fit["quote"] = {"size": size, "lines": len(lines), "truncated": truncated}
        attribution = data.get("attribution", "")
        reserved = 120 if attribution else 0
        top = tpl.margin * 1.6
        block = _text(
            tpl.margin,
            top,
            lines,
            size=size,
            fill=pal.ink,
            family=SERIF,
            line_spacing=1.24,
        )
        parts.append(block)
        if attribution:
            used.append("attribution")
            parts.append(
                _rule(tpl.margin, body_bottom - reserved - 46, 120, pal.accent, 4.0)
            )
            parts.append(
                _text(
                    tpl.margin,
                    body_bottom - reserved,
                    wrap(attribution, chars_per_line(inner, 34))[:2],
                    size=34,
                    fill=pal.accent,
                    family=SANS,
                    weight="600",
                )
            )
        return Card(tpl.id, tpl.width, tpl.height, _close(parts), pal.name, used, omitted, fit)

    kicker = data.get("kicker", "") if tpl.kicker else ""
    headline = data.get("headline", "")
    if not headline and not kicker:
        raise TemplateError(
            f"the {tpl.label.lower()} needs a headline (or at least a kicker);"
            " it will not draw a blank card"
        )
    top = tpl.margin * 1.5
    if kicker:
        used.append("kicker")
        parts.append(
            _text(
                tpl.margin,
                top,
                wrap(kicker.upper(), chars_per_line(inner, 30))[:2],
                size=30,
                fill=pal.accent,
                family=SANS,
                weight="600",
                letter_spacing=2.2,
            )
        )
        top += 52
    else:
        omitted.append("kicker")

    size, lines, truncated = fit_headline(
        headline, width=inner, ladder=tpl.headline_ladder, max_lines=tpl.headline_lines
    )
    fit["headline"] = {"size": size, "lines": len(lines), "truncated": truncated}
    if lines:
        used.append("headline")
        parts.append(
            _text(
                tpl.margin,
                top + size,
                lines,
                size=size,
                fill=pal.ink,
                family=SERIF,
                weight="bold",
                line_spacing=1.14,
            )
        )
        top += size + (len(lines) - 1) * size * 1.14 + 44
    else:
        omitted.append("headline")

    parts.append(_rule(tpl.margin, top, min(220.0, inner * 0.28), pal.rule, 5.0))
    top += 56

    body = data.get("body", "")
    # The deck gets the room that is actually left above the footer, not a fixed line count. On a
    # 720-pixel banner a three-line headline can leave space for one line of body, and text drawn
    # over the source line is worse than a card that reports the deck as shortened. ``body_lines`` on
    # the template stays the ceiling — this can only ever draw fewer lines than it claims.
    body_first = top + 40
    body_lead = 40 * 1.32
    ceiling = (body_bottom - 32.0) if footer else (tpl.height - tpl.margin * 0.6)
    room = int((ceiling - body_first) / body_lead) + 1 if body_first <= ceiling else 0
    available_lines = max(0, min(tpl.body_lines, room))
    if body and available_lines:
        used.append("body")
        blines, btrunc = fit_text(body, size=40, width=inner, max_lines=available_lines)
        fit["body"] = {"size": 40, "lines": len(blines), "truncated": btrunc}
        parts.append(
            _text(
                tpl.margin,
                top + 40,
                blines,
                size=40,
                fill=pal.muted,
                family=SANS,
                line_spacing=1.32,
            )
        )
    else:
        omitted.append("body")

    return Card(tpl.id, tpl.width, tpl.height, _close(parts), pal.name, used, omitted, fit)


def _close(parts: Sequence[str]) -> str:
    return "".join(list(parts) + ["</svg>"])


# --------------------------------------------------------------------------
# the chart
# --------------------------------------------------------------------------


def _numbers(value: object) -> list[tuple[str, float]]:
    """Accept ``(label, number)`` pairs or ``[{"label":…, "value":…}]`` — reject anything else.

    A bar whose value is not a finite number is dropped and counted. Extrapolating a missing figure,
    or treating a string like ``"about 4%"`` as 4, is how a chart starts lying.
    """
    rows: list[tuple[str, float]] = []
    for item in list(value or []):
        if isinstance(item, Mapping):
            label = clean(item.get("label") or item.get("name") or item.get("x"))
            raw = item.get("value", item.get("y"))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            label, raw = clean(item[0]), item[1]
        else:
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        if number != number or number in (float("inf"), float("-inf")):
            continue
        rows.append((label, number))
    return rows


def _format(number: float) -> str:
    """Trim the decimal, never round up into a figure the piece did not state."""
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def _chart_card(
    data: Mapping[str, Any],
    tpl: Template,
    pal: Palette,
    mark: str,
    used: list[str],
    omitted: list[str],
    fit: dict[str, Any],
) -> Card:
    rows = _numbers(data.get("numbers"))
    if not rows:
        raise TemplateError(
            "the chart card has no usable numbers — every value was absent, non-numeric or empty."
            " Nothing is drawn rather than drawing an axis around a guess"
        )
    inner = tpl.width - 2 * tpl.margin
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{tpl.width}" height="{tpl.height}"'
        f' viewBox="0 0 {tpl.width} {tpl.height}" role="img">',
        f'<rect width="{tpl.width}" height="{tpl.height}" fill="{pal.background}"/>',
    ]
    if mark:
        parts.append(
            _text(
                tpl.margin,
                tpl.margin * 0.72,
                [mark],
                size=26,
                fill=pal.accent,
                family=SANS,
                weight="600",
                letter_spacing=3.0,
            )
        )
    top = tpl.margin * 1.4
    headline = data.get("headline", "")
    if headline:
        used.append("headline")
        size, lines, truncated = fit_headline(
            headline, width=inner, ladder=tpl.headline_ladder, max_lines=tpl.headline_lines
        )
        fit["headline"] = {"size": size, "lines": len(lines), "truncated": truncated}
        parts.append(
            _text(
                tpl.margin,
                top + size,
                lines,
                size=size,
                fill=pal.ink,
                family=SERIF,
                weight="bold",
                line_spacing=1.14,
            )
        )
        top += size + (len(lines) - 1) * size * 1.14 + 30
    else:
        omitted.append("headline")

    kicker = data.get("kicker", "")
    if kicker:
        used.append("kicker")
        parts.append(
            _text(
                tpl.margin,
                top + 26,
                [clean(kicker).upper()],
                size=26,
                fill=pal.accent,
                family=SANS,
                weight="600",
                letter_spacing=2.2,
            )
        )
        top += 54

    footnote = data.get("footnote", "") or data.get("footer", "")
    plot_bottom = tpl.height - tpl.margin - (70 if footnote else 20)
    axis_top = top + 20
    plot_height = max(120.0, plot_bottom - axis_top)
    # Bars go from the smallest value's own scale, not from zero, only when every value is positive
    # and the spread is narrow — the honest default is a zero baseline, which is what keeps a 4% and a
    # 40% difference looking like the difference it is.
    high = max(abs(v) for _, v in rows) or 1.0
    count = len(rows)
    slot = inner / count
    bar = min(slot * 0.62, 220.0)
    parts.append(
        f'<line x1="{tpl.margin}" y1="{plot_bottom:g}" x2="{tpl.margin + inner:g}"'
        f' y2="{plot_bottom:g}" stroke="{pal.surface}" stroke-width="3"/>'
    )
    for index, (label, value) in enumerate(rows):
        centre = tpl.margin + slot * (index + 0.5)
        height = abs(value) / high * (plot_height - 90)
        y = plot_bottom - height
        parts.append(
            f'<rect x="{centre - bar / 2:g}" y="{y:g}" width="{bar:g}" height="{height:g}"'
            f' fill="{pal.accent if index == 0 else pal.ink}" opacity="'
            f'{1.0 if index == 0 else 0.45:g}"/>'
        )
        parts.append(
            _text(
                centre,
                y - 22,
                [_format(value)],
                size=42,
                fill=pal.ink,
                family=MONO,
                anchor="middle",
                weight="600",
            )
        )
        label_size = 30 if slot > 240 else 26
        parts.append(
            _text(
                centre,
                plot_bottom + 44,
                wrap(label, chars_per_line(slot * 0.92, label_size))[:2],
                size=label_size,
                fill=pal.muted,
                family=SANS,
                anchor="middle",
            )
        )
    if footnote:
        used.append("footnote")
        parts.append(
            _text(
                tpl.margin,
                tpl.height - tpl.margin * 0.45,
                [clean(footnote)],
                size=26,
                fill=pal.muted,
                family=SANS,
            )
        )
    else:
        omitted.append("footnote")

    fit["bars"] = count
    fit["baseline"] = "zero"
    return Card(tpl.id, tpl.width, tpl.height, _close(parts), pal.name, used, omitted, fit)


# --------------------------------------------------------------------------
# from a brief
# --------------------------------------------------------------------------


def _first_sentence(value: object, limit: int = 240) -> str:
    text = clean(value)
    if not text:
        return ""
    for ending in (". ", "! ", "? "):
        if ending in text:
            text = text.split(ending, 1)[0] + ending[:-1]
            break
    return text[:limit]


def _quote_entries(value: object) -> list[dict[str, str]]:
    """Normalise a stored quote list into ``{"text", "speaker"}`` pairs.

    The extractor writes ``[{"speaker": …, "text": …}, …]`` into ``context_json.quotes``; an older or
    hand-made brief may hold a plain string or a list of strings. All three are read, and a quote with
    no speaker is returned with an empty one — the card then attributes to the source instead of
    inventing a name.
    """
    raw = value
    if isinstance(raw, str):
        text = raw.strip()
        if text[:1] in "[{":
            try:
                raw = json.loads(text)
            except ValueError:
                raw = [part for part in re.split(r"\n+", text) if part.strip()]
        else:
            raw = [text] if text else []
    entries: list[dict[str, str]] = []
    for item in raw if isinstance(raw, (list, tuple)) else []:
        if isinstance(item, Mapping):
            text = clean(item.get("text") or item.get("quote"))
            speaker = clean(item.get("speaker") or item.get("attribution") or item.get("by"))
            if text:
                entries.append({"text": text, "speaker": speaker})
        elif item is not None:
            text = clean(item)
            if text:
                entries.append({"text": text, "speaker": ""})
    return entries


def values_from_brief(
    row: Mapping[str, Any], *, template_name: str = DEFAULT_TEMPLATE, source_line: str = ""
) -> dict[str, Any]:
    """Map a stored brief onto a template's slots.

    Only fields the row holds are passed on. A brief with no ``why_it_matters`` produces a card with
    no body line and an ``omitted`` entry saying so — never a sentence invented to fill the space.
    """
    tpl = template(template_name)
    headline = clean(row.get("headline") or row.get("title"))
    domain = clean(row.get("domain"))
    out: dict[str, Any] = {}
    if domain:
        out["kicker"] = domain
    if tpl.id == "quote":
        entries = _quote_entries(row.get("quotes") or row.get("quotes_json"))
        quote = _first_sentence((entries[0].get("text") if entries else "") or "")
        if quote:
            out["quote"] = quote.strip("\u201c\u201d\"' ")
        out["attribution"] = clean(
            row.get("attribution")
            or (entries[0].get("speaker") if entries else "")
            or source_line
            or headline
        )
    else:
        out["headline"] = headline
        body = _first_sentence(row.get("why_it_matters")) or _first_sentence(row.get("lead"))
        if body:
            out["body"] = body
    foot = source_line or clean(row.get("source") or row.get("source_name"))
    if foot:
        out["footer"] = foot
    numbers = row.get("numbers") or []
    if isinstance(numbers, str):
        numbers = [part for part in re.split(r"\n+|;", numbers) if part.strip()]
    if tpl.id == "chart" and isinstance(numbers, list):
        out["numbers"] = [
            {"label": clean(item), "value": _leading_number(item)}
            for item in numbers[:6]
            if _leading_number(item) is not None
        ]
    return {key: value for key, value in out.items() if value or value == 0}


#: A number with a unit sign touching it is a magnitude the piece is actually claiming.
_SIGNED_NUMBER = re.compile(
    r"(-?\d[\d,]*(?:\.\d+)?)\s*[%]"
    r"|[₹$]\s*(-?\d[\d,]*(?:\.\d+)?)"
    r"|\b(?:rs|inr|usd)\.?\s*(-?\d[\d,]*(?:\.\d+)?)",
    re.I,
)
#: A number after one of these words is an identifier — a statutory section, a case number — and a
#: bar drawn for "Section 37" would be a claim about a quantity the piece never made.
_IDENTIFIER_TAIL = re.compile(
    r"\b(?:section|article|paragraph|para|sub-section|sub-clause|clause|rule|schedule|item"
    r"|petition|appeal|writ|order|bench|no\.?|wp)\s*$",
    re.I,
)


def _leading_number(value: object) -> float | None:
    """The figure a line is *about*, read from text the piece already states.

    Nothing is computed, scaled or inferred — but a digit is not automatically the number, and a bar
    chart turns a wrong pick into a false claim about the story:

    * a signed figure (``4%``, ``$94``, ``₹1,200 crore``) is taken first, because the unit marks it as
      a magnitude rather than a date or an ordinal;
    * a digit inside a word (``Q3``, ``GDP2024``) is not the figure — and neither is one named by an
      identifier word (``Section 37``) or written as a case number (``4451/2026``);
    * a bare four-digit year (1900–2099) is a date, not a quantity, so it is passed over.

    If a line survives none of that, it has no plottable figure and the caller drops the bar rather
    than drawing an invented one.
    """
    text = str(value or "")
    for match in _SIGNED_NUMBER.finditer(text):
        token = next((part for part in match.groups() if part), "")
        try:
            return float(token.replace(",", ""))
        except ValueError:
            continue
    for match in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", text):
        before = text[: match.start()]
        after = text[match.end():]
        if before and (before[-1].isalnum() or before[-1] == "."):
            continue  # Q3, 1.2.3, a digit that is part of a word
        if after and after[0].isalnum():
            continue
        if after[:1] == "/" and after[1:2].isdigit():
            continue  # 4451/2026 is a case number, not a quantity
        if after[:1] == "." and after[1:2].isdigit():
            continue  # 1.2.3 is a numbering
        if _IDENTIFIER_TAIL.search(before):
            continue  # Section 37, WP 4451
        digits = match.group().replace(",", "").lstrip("-")
        if len(digits) == 4 and 1900 <= int(digits) <= 2099:
            continue  # a bare year is when, not how much
        try:
            return float(match.group().replace(",", ""))
        except ValueError:
            continue
    return None


def alt_text(card: Card, headline: str = "") -> str:
    """A description of the picture for a screen reader, from what the card actually shows.

    Instagram and every social route needs alt text, and an image of a headline deserves to say the
    headline. The words come from the caller (the studio passes the stored headline); what the card
    knows on its own is whether it *drew* headline lines at all, so a caller that forgets the argument
    still gets a true description rather than one that claims the picture is blank.
    """
    line = clean(headline)
    drawn = int((card.fit.get("headline") or {}).get("lines") or 0)
    quoted = int((card.fit.get("quote") or {}).get("lines") or 0)
    if card.template == "quote":
        lead = "A quotation set on a plain background."
    elif card.template == "chart":
        lead = f"A bar chart of {card.fit.get('bars', 0)} figure(s) on a zero baseline."
    else:
        lead = "A text card."
    bits = [lead]
    if line:
        bits.append(f"It reads: {line}")
    elif drawn:
        bits.append(f"It sets {drawn} line(s) of headline text.")
    elif quoted:
        bits.append(f"It sets {quoted} line(s) of quoted text.")
    else:
        bits.append("It carries no headline text, only the card's own marks.")
    if "body" in card.used:
        bits.append("One explanatory line follows.")
    if "footer" in card.used:
        bits.append("The source is named at the bottom.")
    bits.append(f"{card.width} by {card.height} pixels.")
    return " ".join(bits)
