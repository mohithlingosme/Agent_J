"""A storyboard, an edit decision list and subtitles — from stored words, with no tool installed.

This module is where a video comes from: the fields a piece already holds, cut into timed scenes. It
is pure and it is arithmetic, which is why it works on this laptop today while FFmpeg is not
installed and Piper is not approved. Nothing in here calls a model, reaches the internet or writes a
file — it turns ``headline``, ``lead``, ``key_points``, ``quotes``, ``numbers`` and ``why_it_matters``
into a scene list with durations, and then into the three text artefacts a video needs: a narration
script, a chapter list, and subtitle cues.

Four rules, and each one is testable:

* **No sentence nobody wrote.** Every scene carries ``source_field`` — the piece key its words came
  from. Three pieces of joinery belong to this module and are the only prose it adds: "The numbers the
  story turns on:" before a chart, "``Speaker`` said:" before a quote, and "Reported from ``outlets``.
  Mohith's Brief." on the end card. A scene that would need an invented bridge line is left out and
  named in ``omitted``, because an explainer that adds a claim the brief does not make is a fabrication
  risk wearing a nice transition.
* **Timings are declared arithmetic, not measured speech.** ``pace_wpm`` is an assumed speaking rate,
  stated in the board's ``pacing`` block with its basis and its per-kind ceilings. A long field is split
  across scenes rather than clamped into one card, because clamping means the audio outlives the
  picture; a quote is the one thing that is never split, so when it overruns, ``spillover_seconds``
  says by how much and :mod:`lexbrief.video.assembly` replaces the estimate with the audio's length.
* **Content is not cut silently.** A format holds so many scenes; when the piece has more, the extras
  are listed in ``omitted`` with the field they came from, and a board that runs long against its
  target says by how much instead of being trimmed to fit.
* **One timing source.** Subtitles, chapters and the assembly plan all read the same
  ``start_seconds``/``duration_seconds`` on the same scenes, so a caption cannot drift out of sync with
  the cut simply because two modules counted differently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence


class StoryboardError(Exception):
    """An unknown format, or a request that cannot be answered from the piece."""


#: The speaking rate a scene's length is estimated at. An assumption, labelled as one: 150 words a
#: minute is deliberate, unhurried narration rather than conversation. A rendered narration file's own
#: duration always beats it.
DEFAULT_PACE_WPM = 150.0

#: A scene shorter than this reads as a flash; longer than this and a still card is a slideshow.
MIN_SCENE_SECONDS = 2.6
MAX_SCENE_SECONDS = 14.0

#: Held at the head of each scene so the cut does not land on the first syllable.
SCENE_PAD_SECONDS = 0.4

#: On-screen text is a headline, not a paragraph: the rest belongs in the narration.
SCREEN_TEXT_LIMIT = 150

#: Subtitle styling that holds up on every platform this publishes to.
CUE_CHARS = 42
CUE_LINES = 2

#: How long one scene may hold, by what kind of scene it is. A point is a sentence; a quoted line of
#: the court's own words has to be heard whole, and the closing argument needs room to make its point,
#: so they get longer cards rather than being cut mid-sentence.
KIND_MAXIMUM_SECONDS: dict[str, float] = {
    "hook": 10.0,
    "context": 14.0,
    "point": 14.0,
    "chart": 20.0,
    "quote": 22.0,
    "closing": 16.0,
    "outro": 6.0,
}


def kind_maximum(kind: str) -> float:
    """The ceiling for one kind of scene, clamped into the module's global bounds."""
    value = float(KIND_MAXIMUM_SECONDS.get(str(kind or ""), MAX_SCENE_SECONDS))
    return round(min(MAX_SCENE_SECONDS * 1.6, max(MIN_SCENE_SECONDS, value)), 2)


def spoken_budget(kind: str, *, pace_wpm: float = DEFAULT_PACE_WPM) -> int:
    """How many words fit in one scene of this kind at this speaking rate.

    The arithmetic is the pad subtracted from the ceiling, times the rate. It exists so a long stored
    field can be *split* across scenes instead of being silently truncated at whatever a duration clamp
    happened to allow.
    """
    rate = max(60.0, float(pace_wpm or DEFAULT_PACE_WPM))
    seconds = max(1.0, kind_maximum(kind) - max(0.0, float(SCENE_PAD_SECONDS)))
    return max(6, int((seconds * rate) / 60.0))


@dataclass(frozen=True)
class VideoFormat:
    """One shape of video, and the budget that shape can carry."""

    id: str
    label: str
    aspect: str
    width: int
    height: int
    template: str  # which :mod:`lexbrief.creative.templates` layout draws its frames
    target_seconds: float
    max_scenes: int
    point_budget: int
    quote_scenes: int
    chart_scene: bool
    description: str

    @property
    def orientation(self) -> str:
        if self.height > self.width:
            return "vertical"
        return "square" if self.width == self.height else "landscape"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "aspect": self.aspect,
            "orientation": self.orientation,
            "resolution": f"{self.width}x{self.height}",
            "pixels": [self.width, self.height],
            "template": self.template,
            "target_seconds": self.target_seconds,
            "max_scenes": self.max_scenes,
            "point_budget": self.point_budget,
            "quote_scenes": self.quote_scenes,
            "chart_scene": self.chart_scene,
            "description": self.description,
        }


#: Three shapes, because those are the three the channels take. ``cards-60s`` matches the
#: ``video_projects.template`` column default so an unplanned row is not a fourth thing.
FORMATS: tuple[VideoFormat, ...] = (
    VideoFormat(
        id="explainer-90s",
        label="Landscape explainer (16:9)",
        aspect="16:9",
        width=1280,
        height=720,
        template="wide",
        target_seconds=90.0,
        max_scenes=10,
        point_budget=4,
        quote_scenes=1,
        chart_scene=True,
        description="YouTube and the site: the whole story, one thought per scene, a chart when the"
        " piece states numbers.",
    ),
    VideoFormat(
        id="cards-60s",
        label="Square cards (1:1)",
        aspect="1:1",
        width=1080,
        height=1080,
        template="square",
        target_seconds=60.0,
        max_scenes=8,
        point_budget=3,
        quote_scenes=1,
        chart_scene=True,
        description="The safe shape everywhere: an embed, a Facebook feed, a LinkedIn carousel turned"
        " into a cut.",
    ),
    VideoFormat(
        id="shorts-45s",
        label="Vertical short (9:16)",
        aspect="9:16",
        width=1080,
        height=1920,
        template="story",
        target_seconds=45.0,
        max_scenes=6,
        point_budget=2,
        quote_scenes=0,
        chart_scene=False,
        description="Reels, Shorts, TikTok: the hook, two points, why it matters. A chart at this"
        " size is unreadable, so this shape never asks for one.",
    ),
)

BY_ID = {item.id: item for item in FORMATS}
DEFAULT_FORMAT = "explainer-90s"


def formats() -> list[dict[str, Any]]:
    """The shapes available, as data the CLI and the panel can both render."""
    return [item.as_dict() for item in FORMATS]


def format_for(name: str = "") -> VideoFormat:
    """One format by id, with the honest complaint when the name is not one of them."""
    key = str(name or DEFAULT_FORMAT).strip().lower()
    found = BY_ID.get(key)
    if found is None:
        raise StoryboardError(
            f"unknown video format {name!r}; this platform builds "
            f"{', '.join(BY_ID)} and nothing else"
        )
    return found


# --------------------------------------------------------------------------
# reading the piece
# --------------------------------------------------------------------------


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])")


def sentences(value: object) -> list[str]:
    """Split stored prose into sentences without a tokenizer, and without folding any in."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return []
    parts = [part.strip() for part in _SENTENCE.split(text)]
    return [part for part in parts if part]


def first_sentence(value: object, *, limit: int = SCREEN_TEXT_LIMIT) -> str:
    """The opening sentence, capped — the on-screen line for a scene whose narration is longer."""
    found = sentences(value)
    text = found[0] if found else re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    tail = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return tail.rstrip(",;:-") + "…"


def _clean(value: object, limit: int = 600) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _read(piece: Mapping[str, Any], name: str, limit: int, notes: list[str]) -> str:
    """One stored prose field, and a warning if the card could not hold all of it.

    Truncation is the one thing a storyboard must not do quietly: a cut-off ``why_it_matters`` reads as
    a complete thought and puts words the brief never finished into the film. So the cut is measured
    here and named, and the field that needs shortening is the thing the owner then edits.
    """
    raw = re.sub(r"\s+", " ", str(piece.get(name) or "")).strip()
    if len(raw) > limit:
        notes.append(
            f"{name} is {len(raw)} characters and a storyboard reads at most {limit}; the last"
            f" {len(raw) - limit} are in no scene. Shorten the field in the brief if they matter."
        )
    return raw[:limit]


def _has_digit(value: object) -> bool:
    return any(character.isdigit() for character in str(value or ""))


def _quote_pair(value: Any, notes: list[str] | None = None) -> tuple[str, str]:
    """(words, attribution) from whatever shape the extractor left behind.

    A quote the storyboard shortens is a misquote, so the ceiling is generous and a cut is reported
    rather than absorbed.
    """
    if isinstance(value, Mapping):
        words = _long_clean(
            value.get("text")
            or value.get("quote")
            or value.get("words")
            or value.get("value"),
            "quote",
            notes,
        )
        who = _clean(
            value.get("attribution") or value.get("speaker") or value.get("source") or value.get("who"),
            120,
        )
        return words, who
    return _long_clean(value, "quote", notes), ""


#: How much prose one scene is read from. Beyond this the field is truncated, and saying so is the whole
#: point of ``notes``: a shortened ``why_it_matters`` is an argument the brief did not finish making.
SPOKEN_FIELD_CHARACTERS = 1200


def _long_clean(value: object, label: str, notes: list[str] | None) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > SPOKEN_FIELD_CHARACTERS and notes is not None:
        notes.append(
            f"a stored {label} is {len(text)} characters long and only the first"
            f" {SPOKEN_FIELD_CHARACTERS} are spoken. It will end mid-sentence on screen; shorten it in"
            " the brief rather than in the film."
        )
    return text[:SPOKEN_FIELD_CHARACTERS]


def _point_text(value: Any, notes: list[str] | None = None) -> str:
    if isinstance(value, Mapping):
        return _long_clean(
            value.get("text") or value.get("point") or value.get("value") or value.get("claim"),
            "key point",
            notes,
        )
    return _long_clean(value, "key point", notes)


# --------------------------------------------------------------------------
# the board
# --------------------------------------------------------------------------


def scene_identity(*, item_id: str, project_id: str, position: int) -> str:
    """The media id one scene's frame owns, stable across re-renders of the same cut.

    Derived from the piece, the project and the position — never from the file name, which §21 makes
    the id's own downstream product. Moving a scene changes its identity, which is correct: a scene at
    a new position is a different frame in a different place.
    """
    from lexbrief.storage.migrations import deterministic_id

    return deterministic_id(
        "ast", item_id or "unassigned", project_id or "unplanned", f"scene-{int(position)}"
    )


def duration_for(text: object, *, pace_wpm: float = DEFAULT_PACE_WPM, pad: float = SCENE_PAD_SECONDS,
                 minimum: float = MIN_SCENE_SECONDS, maximum: float = MAX_SCENE_SECONDS) -> float:
    """How long a spoken line takes at an assumed rate — an estimate that says so."""
    words = len([word for word in str(text or "").split() if word.strip()])
    rate = max(60.0, float(pace_wpm or DEFAULT_PACE_WPM))
    seconds = (words / rate) * 60.0 + max(0.0, float(pad))
    if words == 0:
        return round(minimum, 2)
    return round(min(maximum, max(minimum, seconds)), 2)


def _clause_split(sentence: str, max_words: int) -> tuple[str, str]:
    """One over-long sentence, divided at clause boundaries — the words kept, never reworded.

    A stored paragraph is sometimes a single sentence with four clauses in it. Cutting at ", " keeps the
    quotation accurate and gives the card a natural place to change; cutting at a fixed character count
    would land mid-phrase and read like a subtitle that lost its breath.
    """
    if max_words < 1:
        return "", sentence
    words = sentence.split()
    if len(words) <= max_words:
        return sentence, ""
    pieces = re.split(r"(?<=[,;:])\s+", sentence)
    head: list[str] = []
    count = 0
    index = 0
    for piece in pieces:
        size = len(piece.split())
        if head and count + size > max_words:
            break
        head.append(piece)
        count += size
        index += 1
    kept = " ".join(head).strip()
    if not kept or len(kept.split()) > max_words:
        return " ".join(words[:max_words]), " ".join(words[max_words:]).strip()
    if index >= len(pieces):
        return sentence.strip(), ""  # the clauses held the whole sentence, so there was nothing to split
    rest = " ".join(pieces[index:]).strip()
    if not rest:
        return " ".join(words[:max_words]), " ".join(words[max_words:]).strip()
    return kept, rest


def spoken_chunks(value: object, max_words: int) -> list[str]:
    """Stored prose divided into speakable chunks, each of which fits one scene of this kind.

    Sentences are kept whole and in order; only a single sentence longer than a whole scene is split,
    and then at a clause boundary. Nothing is reworded, joined or summarised, so a narration line
    remains exactly what the brief said — and when the format has no room for a later chunk, the caller
    names that chunk in ``omitted`` rather than dropping it.
    """
    limit = max(1, int(max_words))
    parts = sentences(value) or [re.sub(r"\s+", " ", str(value or "")).strip()]
    chunks: list[str] = []
    current: list[str] = []
    count = 0

    def flush() -> None:
        nonlocal current, count
        joined = " ".join(current).strip()
        if joined:
            chunks.append(joined)
        current, count = [], 0

    for part in parts:
        part = re.sub(r"\s+", " ", str(part or "")).strip()
        if not part:
            continue
        size = len(part.split())
        if count and count + size > limit:
            flush()
        while size > limit:
            head, part = _clause_split(part, max(1, limit - count))
            if not head:
                break
            if count:
                current.append(head)
                flush()
            else:
                chunks.append(head)
            size = len(part.split())
        if not part:
            continue
        current.append(part)
        count += size
    flush()
    return chunks


def build(
    piece: Mapping[str, Any],
    *,
    format_id: str = DEFAULT_FORMAT,
    target_seconds: float = 0.0,
    pace_wpm: float = DEFAULT_PACE_WPM,
    max_scenes: int = 0,
    project_id: str = "",
) -> dict[str, Any]:
    """Cut one stored piece into timed scenes, and account for every word that did not make it.

    ``piece`` is the mapping from :func:`lexbrief.creative.studio.values_for_item`. The scene order is
    an editorial shape — hook, what happened, the points, a figure or a quote, why it matters — and
    each scene reports which piece field fed it. A piece with no headline and nothing to say produces
    an empty board with ``blocked`` set, rather than a card of decorative text.
    """
    spec = format_for(format_id)
    target = float(target_seconds or 0) or spec.target_seconds
    ceiling = int(max_scenes) if int(max_scenes or 0) > 0 else spec.max_scenes
    field_notes: list[str] = []
    headline = _read(piece, "headline", 300, field_notes)
    lead = _read(piece, "lead", SPOKEN_FIELD_CHARACTERS, field_notes)
    what = _read(piece, "what_happened", SPOKEN_FIELD_CHARACTERS, field_notes)
    why = _read(piece, "why_it_matters", SPOKEN_FIELD_CHARACTERS, field_notes)
    body = _read(piece, "body", 4000, field_notes)
    points = [_point_text(item, field_notes) for item in (piece.get("key_points") or [])]
    points = [item for item in points if item]
    quotes = [
        pair for pair in (_quote_pair(item, field_notes) for item in (piece.get("quotes") or [])) if pair[0]
    ]
    numbers = [str(item).strip() for item in (piece.get("numbers") or []) if _has_digit(item)]
    item_id = _clean(piece.get("item_id"), 80)

    board: dict[str, Any] = {
        "item_id": item_id,
        "project_id": project_id,
        "format_id": spec.id,
        "format": spec.as_dict(),
        "title": headline or first_sentence(lead or what or body, limit=90),
        "target_seconds": round(target, 2),
        "pace_wpm": float(pace_wpm),
        "pacing": {
            "basis": "assumed speaking rate",
            "words_per_minute": float(pace_wpm),
            "pad_seconds": float(SCENE_PAD_SECONDS),
            "min_scene_seconds": MIN_SCENE_SECONDS,
            "max_scene_seconds": MAX_SCENE_SECONDS,
            "kind_limits": {key: kind_maximum(key) for key in KIND_MAXIMUM_SECONDS},
            "words_per_scene": {
                key: spoken_budget(key, pace_wpm=pace_wpm) for key in KIND_MAXIMUM_SECONDS
            },
            "note": "estimated, not spoken: a rendered narration file's own measured length replaces"
            " these numbers when one exists",
        },
        "scenes": [],
        "omitted": [],
        "warnings": list(field_notes),
        "truncated": bool(field_notes),
        "blocked": "",
        "cost_inr": 0.0,
    }
    if not (headline or lead or what or why or points or body):
        board["blocked"] = (
            f"nothing to storyboard for {item_id or 'this piece'}: the stored piece has no headline,"
            " no lead, no points and no body. A video cannot be assembled from a blank document."
        )
        board["total_seconds"] = 0.0
        board["over_target_seconds"] = 0.0
        board["under_target_seconds"] = round(target, 2)
        board["scene_count"] = 0
        board["split_fields"] = []
        # The same keys a built board carries, so a caller can read ``board['chapters']['notes']`` on a
        # blocked piece without first asking whether the build got that far.
        board["chapters"] = chapters(board)
        board["cue_count"] = 0
        return board

    drafts: list[dict[str, Any]] = []
    spoken = 0.0
    groups = {"next": 0}

    # A split is what a long field needs, not what it is owed. Without a reservation, the extra cards for
    # ``lead`` and ``why_it_matters`` would eat the room the points, the chart and the quote are standing
    # in, and the shape of the story would be set by sentence lengths. So the one-scene-per-beat skeleton
    # is counted first, and only what the ceiling leaves over may be split.
    outlets = _clean(piece.get("source_line"), 120)
    skeleton = 1
    if what or lead or body:
        skeleton += 1
    skeleton += min(len(points), spec.point_budget)
    if spec.chart_scene and len(numbers) >= 2:
        skeleton += 1
    skeleton += min(len(quotes), spec.quote_scenes)
    if why:
        skeleton += 1
    if outlets:
        skeleton += 1
    parts_left = {"room": max(0, ceiling - skeleton)}

    def add(
        kind: str,
        *,
        narration: str,
        screen: str = "",
        source_field: str,
        extra: Mapping[str, Any] | None = None,
        splittable: bool = False,
    ) -> None:
        """Append one scene — or, for a long stored field, the several scenes it has to become.

        ``splittable`` is what keeps narration honest. A 75-word ``why_it_matters`` cannot be spoken in
        one card, and clamping its duration to fit would mean the audio running past the cut. So the
        field is divided at sentence boundaries and each part gets its own scene while the format has
        room for it; whatever is left over is named in ``omitted`` with the limit that excluded it.
        """
        nonlocal spoken
        whole = _clean(narration, 1200)
        if not whole:
            return
        limit = kind_maximum(kind)
        if splittable:
            chunks = spoken_chunks(whole, spoken_budget(kind, pace_wpm=pace_wpm)) or [whole]
        else:
            chunks = [whole]
        groups["next"] += 1
        group = groups["next"]
        for index, chunk in enumerate(chunks):
            seconds = duration_for(chunk, pace_wpm=pace_wpm, maximum=limit)
            if index:
                reason = ""
                if not parts_left["room"]:
                    reason = (
                        f"'{spec.id}' has no spare scene left to split this field across (its budget is"
                        f" {ceiling} scenes)"
                    )
                elif len(drafts) >= ceiling:
                    reason = f"the {ceiling}-scene ceiling of '{spec.id}'"
                elif spoken + seconds > target + 0.5:
                    reason = f"the {round(target)}s target of '{spec.id}'"
                if reason:
                    board["omitted"].append(
                        {
                            "reason": reason,
                            "source_field": source_field,
                            "text": " ".join(chunks[index:])[:160],
                        }
                    )
                    return
                parts_left["room"] -= 1
            drafts.append(
                {
                    "kind": kind,
                    "narration": chunk,
                    "screen_text": _clean(screen if index == 0 and screen else first_sentence(chunk),
                                          SCREEN_TEXT_LIMIT),
                    "source_field": source_field,
                    "card": dict(extra or {}) if index == 0 else {},
                    "group": group,
                    "part": index + 1,
                }
            )
            spoken = round(spoken + seconds, 2)

    add("hook", narration=headline or first_sentence(lead or what), source_field="headline")
    opening = what or lead or (sentences(body)[0] if body else "")
    if opening:
        add(
            "context",
            narration=opening,
            screen=first_sentence(opening),
            source_field="what_happened" if what else ("lead" if lead else "body"),
            splittable=True,
        )
    if points:
        for point in points[: spec.point_budget]:
            add(
                "point",
                narration=point,
                screen=first_sentence(point),
                source_field="key_points_json",
                splittable=True,
            )
        for dropped in points[spec.point_budget :]:
            board["omitted"].append(
                {
                    "reason": f"'{spec.id}' holds {spec.point_budget} point scene(s)",
                    "source_field": "key_points_json",
                    "text": dropped[:160],
                }
            )
    if spec.chart_scene and len(numbers) >= 2:
        add(
            "chart",
            narration="The numbers the story turns on: " + "; ".join(numbers[:4]),
            screen="By the numbers",
            source_field="context_json.numbers",
            extra={"numbers": numbers[:6]},
        )
    elif len(numbers) >= 2:
        board["omitted"].append(
            {
                "reason": f"'{spec.id}' carries no chart scene",
                "source_field": "context_json.numbers",
                "text": "; ".join(numbers[:3])[:160],
            }
        )
    for quote in quotes[: spec.quote_scenes]:
        who = quote[1] or ""
        add(
            "quote",
            narration=(f"{who} said: " if who else "") + quote[0],
            screen=first_sentence(quote[0], limit=120),
            source_field="context_json.quotes",
            extra={"quote": quote[0], "attribution": who},
        )
    if why:
        add(
            "closing",
            narration=why,
            screen=first_sentence(why),
            source_field="why_it_matters",
            splittable=True,
        )
    if outlets:
        # An end card that names where the reporting came from is information, not decoration. With no
        # stored source line there is nothing to say here, so no scene is added.
        #
        # The stored line is written for a card, and a card can carry "businessstandard +2 more". Read
        # aloud it is "businessstandard plus two more", which is not English. The on-screen text keeps
        # the stored form; only the spoken line is turned into words.
        spoken_outlets = re.sub(
            r"\s*\+\s*(\d+)\s+more\b",
            lambda match: f" and {match.group(1)} other outlet" + ("s" if match.group(1) != "1" else ""),
            outlets,
        )
        add(
            "outro",
            narration=f"Reported from {spoken_outlets}. Mohith's Brief.",
            screen=outlets,
            source_field="event_sources",
        )

    if len(drafts) > ceiling:
        # The shape survives the trim: the hook and the ending stay, and the middle is cut from the
        # back, so a video that runs short of room loses a point rather than its close.
        essential = {"hook", "context", "closing", "outro"}
        room = max(0, ceiling - sum(1 for draft in drafts if draft["kind"] in essential))
        kept: list[dict[str, Any]] = []
        spare = 0
        for draft in drafts:
            if draft["kind"] in essential:
                kept.append(draft)
                continue
            spare += 1
            if spare <= room:
                kept.append(draft)
                continue
            board["omitted"].append(
                {
                    "reason": f"the {ceiling}-scene ceiling of '{spec.id}'",
                    "source_field": draft["source_field"],
                    "text": draft["screen_text"][:160],
                }
            )
        drafts = kept

    scenes: list[dict[str, Any]] = []
    cursor = 0.0
    rate = max(60.0, float(pace_wpm or DEFAULT_PACE_WPM))
    for index, draft in enumerate(drafts, start=1):
        limit = kind_maximum(draft["kind"])
        seconds = duration_for(draft["narration"], pace_wpm=pace_wpm, maximum=limit)
        words = len([word for word in str(draft["narration"]).split() if word.strip()])
        # A quote has to be read whole, so it is the one kind that may not split. When it is longer than
        # its card, the honest answer is the number of seconds it will overrun by — assembly adds them
        # back from the narration file's measured length instead of cutting the speaker off.
        spillover = round(max(0.0, (words / rate) * 60.0 + SCENE_PAD_SECONDS - seconds), 2)
        scenes.append(
            {
                "position": index,
                "kind": draft["kind"],
                "text": draft["screen_text"],
                "narration": draft["narration"],
                "source_field": draft["source_field"],
                "template": spec.template,
                "size": [spec.width, spec.height],
                "duration_seconds": seconds,
                "start_seconds": round(cursor, 2),
                "asset_id": scene_identity(item_id=item_id, project_id=project_id, position=index),
                "card": draft["card"],
                "words": words,
                "part": draft.get("part", 1),
                "spillover_seconds": spillover,
                "timing_basis": "estimated speaking rate" if not spillover else "estimated, runs long",
                "status": "planned",
            }
        )
        if spillover > 0.5:
            board["warnings"].append(
                f"scene {index} ({draft['kind']}) needs {round(seconds + spillover, 1)}s to speak but is"
                f" carded at {seconds}s. Nothing was cut to fit: the rendered narration sets the real"
                " length, so the cut will be that much longer."
            )
        cursor = round(cursor + seconds, 2)
    # ``parts`` is stamped after the fact so it counts the scenes that survived, not the chunks the field
    # was divided into before the ceiling and the target rejected some of them.
    tallies: dict[int, int] = {}
    for draft in drafts:
        key = int(draft.get("group") or 0)
        tallies[key] = max(tallies.get(key, 0), int(draft.get("part") or 1))
    for draft, scene in zip(drafts, scenes):
        scene["parts"] = tallies.get(int(draft.get("group") or 0), 1)
    board["scenes"] = scenes
    board["total_seconds"] = round(cursor, 2)
    board["over_target_seconds"] = round(max(0.0, cursor - target), 2)
    board["under_target_seconds"] = round(max(0.0, target - cursor), 2)
    board["scene_count"] = len(scenes)
    board["split_fields"] = sorted(
        {
            str(scene["source_field"])
            for scene in scenes
            if int(scene.get("parts") or 1) > 1
        }
    )
    # A beat the piece cannot supply is the operator's business, not something to paper over with a
    # decorative card. These are the holes an editor would want named before a render is queued.
    if not why:
        board["warnings"].append(
            "this piece stores no why_it_matters, so the cut has no closing beat and ends on its last"
            " point or its source card. Nothing was written in to fill the gap."
        )
    if not quotes:
        board["warnings"].append(
            "no stored quote to voice, so this cut has no quote scene. The extractor found none in the"
            " brief's context_json.quotes."
        )
    if spec.chart_scene and len(numbers) < 2:
        board["warnings"].append(
            f"only {len(numbers)} figure with a digit in it is stored, so the chart card has nothing to"
            " draw and no chart scene was built. A chart needs at least two real numbers."
        )
    if board["under_target_seconds"] > 0.15 * target and board["omitted"]:
        board["warnings"].append(
            f"the cut runs {board['under_target_seconds']}s under its {round(target)}s target while"
            f" {len(board['omitted'])} stored line(s) sit omitted. The format's scene budget, not the"
            " piece, is what left the room empty — raise max_scenes or the format's point budget to use"
            " it."
        )
    # Computed once, here, so the preview page, the assembly plan and the report all read the same
    # numbers instead of each re-deriving them and drifting apart.
    board["chapters"] = chapters(board)
    board["cue_count"] = len(cues(board))
    if board["over_target_seconds"] > 0.5:
        board["warnings"].append(
            f"the story runs {board['total_seconds']}s against a {target}s target. Nothing was cut to"
            " fit: shorten the narration in the brief, or accept the longer cut."
        )
    if not board["scenes"]:
        board["blocked"] = "the piece produced no scenes at all"
    return board


# --------------------------------------------------------------------------
# the same timings, in the three shapes a publish needs
# --------------------------------------------------------------------------


def clock(seconds: object, *, style: str = "short") -> str:
    """Seconds to a timecode. ``short`` is ``MM:SS`` for chapter lists, ``long``/``srt`` are
    ``HH:MM:SS,mmm``, and ``vtt`` is the same with the dot WebVTT requires and SubRip does not accept.

    Negative input reads as zero rather than as a minus sign in a timecode, because a subtitle file
    with ``-00:00:01`` in it is rejected by every uploader, and a board can transiently hold a negative
    offset if a scene's measured narration came in shorter than its estimate.
    """
    try:
        total = max(0.0, float(seconds or 0))
    except (TypeError, ValueError):
        total = 0.0
    hours, remainder = divmod(int(total), 3600)
    minutes, secs = divmod(remainder, 60)
    millis = int(round((total - int(total)) * 1000)) % 1000
    if style == "short":
        return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
    mark = "." if style == "vtt" else ","
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{mark}{millis:03d}"


def _cue_groups(words: Sequence[str], limit: int) -> list[list[str]]:
    """Chunk spoken words into subtitle cues of at most ``limit`` characters."""
    groups: list[list[str]] = []
    current: list[str] = []
    length = 0
    for word in words:
        addition = len(word) + (1 if current else 0)
        if current and length + addition > limit:
            groups.append(current)
            current, length = [word], len(word)
        else:
            current.append(word)
            length += addition
    if current:
        groups.append(current)
    return groups


def cues(board: Mapping[str, Any], *, chars: int = CUE_CHARS, lines: int = CUE_LINES) -> list[dict[str, Any]]:
    """Subtitle cues across the whole board, timed by words within each scene.

    A scene's narration is split into cues no wider than ``chars * lines`` and its duration is divided
    among them in proportion to their word counts, so a longer cue stays on screen longer. This is the
    only place cue timing is computed: :func:`subtitles` renders it, and the assembly plan hands the
    same list to FFmpeg, so the burned-in text and the sidecar file cannot disagree.
    """
    limit = max(16, int(chars) * max(1, int(lines)))
    out: list[dict[str, Any]] = []
    for scene in board.get("scenes") or []:
        words = [word for word in str(scene.get("narration") or "").split() if word.strip()]
        duration = float(scene.get("duration_seconds") or 0.0)
        start = float(scene.get("start_seconds") or 0.0)
        if not words or duration <= 0:
            continue
        groups = _cue_groups(words, limit)
        spoken = sum(len(group) for group in groups)
        cursor = start
        for group in groups:
            share = duration * (len(group) / max(1, spoken))
            out.append(
                {
                    "number": len(out) + 1,
                    "start_seconds": round(cursor, 3),
                    "end_seconds": round(cursor + share, 3),
                    "text": " ".join(group),
                    "position": int(scene.get("position") or 0),
                }
            )
            cursor = round(cursor + share, 3)
    return out


def subtitles(board: Mapping[str, Any], *, style: str = "srt") -> str:
    """The caption file, as text: SubRip by default, WebVTT on request.

    Written from the board, not from audio, because there is no audio yet on a machine without Piper.
    That is a real limitation and the header says so: these cues follow the *estimated* speaking rate,
    so the honest next step once a narration track exists is either to re-time from its measured
    length here, or to align with whisper.cpp — which is listed as unavailable until it is installed.
    """
    kind = str(style or "srt").strip().lower()
    entries = cues(board)
    if kind == "vtt":
        lines = ["WEBVTT", "", "NOTE Timed from the storyboard's estimated speaking rate."]
        for entry in entries:
            lines.append(f"{clock(entry['start_seconds'], style='long').replace(',', '.')} --> "
                         f"{clock(entry['end_seconds'], style='long').replace(',', '.')}")
            lines.append(entry["text"])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"
    blocks = []
    for entry in entries:
        blocks.append(
            f"{entry['number']}\n"
            f"{clock(entry['start_seconds'], style='long')} --> "
            f"{clock(entry['end_seconds'], style='long')}\n{entry['text']}"
        )
    return ("\n\n".join(blocks) + "\n\n") if blocks else ""


def chapters(board: Mapping[str, Any]) -> dict[str, Any]:
    """The chapter list a description block needs, with its own validity report.

    YouTube wants the first chapter at ``00:00`` and each chapter at least ten seconds long. Both are
    checked here rather than assumed, and ``usable`` says whether the list can be pasted as it stands —
    a platform that silently ignores a malformed chapter list is exactly the kind of quiet failure this
    platform reports instead.

    Only the first scene of a split field opens a chapter: a ``why_it_matters`` that runs over three
    cards is one section of the story, not three chapters the viewer has to skip through.
    """
    scenes = list(board.get("scenes") or [])
    openers = [scene for scene in scenes if int(scene.get("part") or 1) <= 1]
    rows = []
    for scene in (openers or scenes):
        title = str(scene.get("text") or scene.get("kind") or "").strip()
        rows.append(
            {
                "start": clock(scene.get("start_seconds") or 0),
                "start_seconds": float(scene.get("start_seconds") or 0),
                "title": (title[:60] or f"Scene {scene.get('position')}").rstrip(" ."),
                "kind": scene.get("kind"),
            }
        )
    gaps = [
        round(rows[index + 1]["start_seconds"] - rows[index]["start_seconds"], 2)
        for index in range(len(rows) - 1)
    ]
    short = [value for value in gaps if value < 10]
    notes: list[str] = []
    if not rows:
        notes.append("no scenes, so no chapters")
    else:
        if rows[0]["start_seconds"] != 0:
            notes.append("the first chapter does not start at 00:00")
        if short:
            notes.append(
                f"{len(short)} chapter(s) shorter than the 10 seconds YouTube requires — it would"
                " ignore the list, so it is marked unusable rather than shipped as if it worked"
            )
    return {
        "items": rows,
        "count": len(rows),
        "usable": bool(rows) and not notes,
        "notes": notes,
        "shortest_seconds": round(min(gaps), 2) if gaps else 0.0,
    }


def script_markdown(board: Mapping[str, Any]) -> str:
    """The narration as a script a person can read into a microphone, scene by scene.

    This is the artefact that makes the no-narration route useful: with Piper unapproved, the same
    timings drive a hand record, and the script says what to say and for how long, with the field each
    line came from printed under it.
    """
    spec = dict(board.get("format") or {})
    lines = [
        f"# {board.get('title') or 'Untitled'} — {spec.get('label', '')}".rstrip(" —"),
        "",
        f"Target {board.get('target_seconds')}s, storyboarded to {board.get('total_seconds')}s,"
        f" {len(board.get('scenes') or [])} scenes at {spec.get('resolution', '')} ({spec.get('aspect', '')}).",
        f"Estimated at {board.get('pace_wpm')} words per minute — an assumption, not a measured track.",
        "",
    ]
    for scene in board.get("scenes") or []:
        part = _part_label(scene)
        lines.append(
            f"## {clock(scene['start_seconds'])} · scene {scene['position']}"
            f" · {scene['kind']}{part} · {scene['duration_seconds']}s"
        )
        lines.append("")
        lines.append(str(scene.get("narration") or "").strip() or "*(no narration)*")
        lines.append("")
        if str(scene.get("text") or "") != str(scene.get("narration") or ""):
            lines.append(f"On screen: {scene['text']}")
            lines.append("")
        lines.append(f"*From the stored field* `{scene['source_field']}`.")
        lines.append("")
    if board.get("omitted"):
        lines.append("## Left out of this cut")
        lines.append("")
        for item in board["omitted"]:
            lines.append(f"- {item['text']} — {item['reason']} (`{item['source_field']}`)")
        lines.append("")
    for warning in board.get("warnings") or []:
        lines.append(f"> {warning}")
    return "\n".join(lines).rstrip() + "\n"


def render_markdown(board: Mapping[str, Any]) -> str:
    """The board on one screen, for ``video plan`` and for the project report."""
    spec = dict(board.get("format") or {})
    lines = [
        "## Storyboard",
        "",
        f"- format: {spec.get('label', board.get('format_id', ''))} ({spec.get('resolution', '')},"
        f" {spec.get('orientation', '')})",
        f"- scenes: {len(board.get('scenes') or [])} totalling {board.get('total_seconds')}s"
        f" against a {board.get('target_seconds')}s target",
        f"- timing basis: {board.get('pace_wpm')} wpm assumed, plus {SCENE_PAD_SECONDS}s per scene",
        f"- cost: ₹{float(board.get('cost_inr') or 0.0):.2f}",
    ]
    if board.get("split_fields"):
        lines.append(
            "- fields that ran over one card: "
            + ", ".join(f"`{name}`" for name in board["split_fields"])
            + " — split at sentence boundaries, so nothing had to be shortened to fit"
        )
    if board.get("blocked"):
        lines += ["", f"**Blocked:** {board['blocked']}"]
        return "\n".join(lines)
    lines += ["", "| # | at | secs | kind | on screen | from |", "| --- | --- | --- | --- | --- | --- |"]
    for scene in board.get("scenes") or []:
        kind = str(scene["kind"])
        part = _part_label(scene)
        lines.append(
            f"| {scene['position']} | {clock(scene['start_seconds'])} | {scene['duration_seconds']}"
            f" | {kind}{part} | {_clip(scene['text'], 58)} | `{scene['source_field']}` |"
        )
    if board.get("omitted"):
        lines += ["", "**Left out:**"] + [
            f"- {item['text']} — {item['reason']}" for item in board["omitted"]
        ]
    if board.get("warnings"):
        lines += ["", "**Said out loud:**"] + [f"- {warning}" for warning in board["warnings"]]
    listed = dict(board.get("chapters") or {})
    if listed:
        lines += ["", f"Chapters: {listed.get('count', 0)}"
                  f"{' (usable)' if listed.get('usable') else ' (not usable as a list)'}"]
        for note in listed.get("notes") or []:
            lines.append(f"- {note}")
    if board.get("cue_count") is not None:
        lines.append(f"Subtitle cues: {board['cue_count']}")
    return "\n".join(lines)


def _part_label(scene: Mapping[str, Any]) -> str:
    """`` (part 2 of 3)`` when a stored field runs over more than one card, and nothing otherwise.

    Printed because a viewer of the plan needs to know that two scenes are one argument continued, not
    two arguments the brief made separately.
    """
    parts = int(scene.get("parts") or 1)
    part = int(scene.get("part") or 1)
    if parts <= 1:
        return ""
    return f" (part {part} of {parts})"


def _clip(value: object, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
