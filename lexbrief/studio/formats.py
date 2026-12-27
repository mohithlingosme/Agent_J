"""Writing formats (MB4-01): eleven platform contracts and offline generation from brief + dossier.

Every output of Script Studio is validated by a Pydantic model before anything is stored.
Each model forbids extra fields and enforces the platform's shape: an X thread is a list of
posts no longer than 280 characters each, a carousel is numbered slides, a documentary is
numbered scenes, and so on. :func:`validate_draft` is the single door: a payload that does
not fit the contract is refused with field-located errors, never stored.

Generation is deterministic and offline. It reads only the editorial brief and the research
dossier handed to it — no model call, no network, no template sentence that states a fact.
Structural labels ("What happened", "Why it matters", "Slide 2") and platform scaffolding
(hashtags built from headline words, a sign-off) are the only words that do not come from
the brief or the dossier. When the brief has too little material for a format's minimum
shape, generation refuses with a clear message instead of padding with invented copy.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

__all__ = [
    "FORMATS",
    "FORMAT_LABELS",
    "PLATFORM_FOR_FORMAT",
    "FormatError",
    "DRAFT_MODELS",
    "validate_draft",
    "render_draft",
    "generate_draft",
]

#: The eleven formats from brief §4.5, in the order they are listed there.
FORMATS: tuple[str, ...] = (
    "website_article",
    "youtube_documentary",
    "youtube_shorts",
    "linkedin_post",
    "linkedin_carousel",
    "instagram_reel",
    "instagram_carousel",
    "facebook_post",
    "x_thread",
    "threads_post",
    "newsletter_draft",
)

FORMAT_LABELS: dict[str, str] = {
    "website_article": "Website article",
    "youtube_documentary": "YouTube documentary script",
    "youtube_shorts": "YouTube Shorts script",
    "linkedin_post": "LinkedIn post",
    "linkedin_carousel": "LinkedIn carousel outline",
    "instagram_reel": "Instagram Reel script",
    "instagram_carousel": "Instagram carousel outline",
    "facebook_post": "Facebook adaptation",
    "x_thread": "X thread",
    "threads_post": "Threads post",
    "newsletter_draft": "Newsletter draft",
}

PLATFORM_FOR_FORMAT: dict[str, str] = {
    "website_article": "website",
    "youtube_documentary": "youtube",
    "youtube_shorts": "youtube",
    "linkedin_post": "linkedin",
    "linkedin_carousel": "linkedin",
    "instagram_reel": "instagram",
    "instagram_carousel": "instagram",
    "facebook_post": "facebook",
    "x_thread": "x",
    "threads_post": "threads",
    "newsletter_draft": "newsletter",
}

Line = Annotated[str, Field(min_length=1, max_length=500)]
Point = Annotated[str, Field(min_length=1, max_length=300)]
Post = Annotated[str, Field(min_length=1, max_length=280)]
Paragraph = Annotated[str, Field(min_length=1, max_length=3000)]


class FormatError(ValueError):
    """A draft failed its format contract or could not be generated; carries field locations."""

    def __init__(self, message: str, *, errors: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.errors = list(errors or [])


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Scene(_Base):
    scene_number: int = Field(ge=1, le=60)
    narration: str = Field(min_length=1, max_length=2000)
    visual_note: str = Field(default="", max_length=500)


class Slide(_Base):
    slide_number: int = Field(ge=1, le=20)
    heading: str = Field(min_length=1, max_length=140)
    body: str = Field(min_length=1, max_length=1000)
    visual_note: str = Field(default="", max_length=300)


class Section(_Base):
    heading: str = Field(min_length=1, max_length=140)
    paragraphs: list[Paragraph] = Field(min_length=1, max_length=12)


class WebsiteArticle(_Base):
    format: Literal["website_article"] = "website_article"
    headline: str = Field(min_length=1, max_length=200)
    standfirst: str = Field(min_length=1, max_length=600)
    sections: list[Section] = Field(min_length=1, max_length=12)
    key_points: list[Point] = Field(default_factory=list, max_length=10)
    why_it_matters: str = Field(default="", max_length=1200)
    sources: list[Line] = Field(default_factory=list, max_length=20)
    caveats: list[Line] = Field(default_factory=list, max_length=20)


class YouTubeDocumentaryScript(_Base):
    format: Literal["youtube_documentary"] = "youtube_documentary"
    title: str = Field(min_length=1, max_length=200)
    hook: str = Field(min_length=1, max_length=600)
    scenes: list[Scene] = Field(min_length=3, max_length=24)
    closing: str = Field(min_length=1, max_length=1000)
    sources: list[Line] = Field(default_factory=list, max_length=20)
    caveats: list[Line] = Field(default_factory=list, max_length=20)
    estimated_duration_seconds: int = Field(ge=30, le=3600)

    @model_validator(mode="after")
    def _numbered(self) -> "YouTubeDocumentaryScript":
        numbers = [scene.scene_number for scene in self.scenes]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("scenes must be numbered 1..n in order")
        return self


class YouTubeShortsScript(_Base):
    format: Literal["youtube_shorts"] = "youtube_shorts"
    title: str = Field(min_length=1, max_length=200)
    hook: str = Field(min_length=1, max_length=600)
    scenes: list[Scene] = Field(min_length=2, max_length=8)
    cta: str = Field(min_length=1, max_length=200)
    hashtags: list[Line] = Field(default_factory=list, max_length=10)
    estimated_duration_seconds: int = Field(ge=10, le=60)

    @model_validator(mode="after")
    def _numbered(self) -> "YouTubeShortsScript":
        numbers = [scene.scene_number for scene in self.scenes]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("scenes must be numbered 1..n in order")
        return self


class LinkedInPost(_Base):
    format: Literal["linkedin_post"] = "linkedin_post"
    text: str = Field(min_length=1, max_length=3000)
    hashtags: list[Line] = Field(default_factory=list, max_length=5)
    sources: list[Line] = Field(default_factory=list, max_length=10)
    caveats: list[Line] = Field(default_factory=list, max_length=20)


class LinkedInCarouselOutline(_Base):
    format: Literal["linkedin_carousel"] = "linkedin_carousel"
    title: str = Field(min_length=1, max_length=200)
    slides: list[Slide] = Field(min_length=3, max_length=12)
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[Line] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _numbered(self) -> "LinkedInCarouselOutline":
        numbers = [slide.slide_number for slide in self.slides]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("slides must be numbered 1..n in order")
        return self


class InstagramReelScript(_Base):
    format: Literal["instagram_reel"] = "instagram_reel"
    title: str = Field(min_length=1, max_length=200)
    hook: str = Field(min_length=1, max_length=600)
    scenes: list[Scene] = Field(min_length=2, max_length=8)
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[Line] = Field(default_factory=list, max_length=10)
    estimated_duration_seconds: int = Field(ge=10, le=90)

    @model_validator(mode="after")
    def _numbered(self) -> "InstagramReelScript":
        numbers = [scene.scene_number for scene in self.scenes]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("scenes must be numbered 1..n in order")
        return self


class InstagramCarouselOutline(_Base):
    format: Literal["instagram_carousel"] = "instagram_carousel"
    title: str = Field(min_length=1, max_length=200)
    slides: list[Slide] = Field(min_length=3, max_length=10)
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[Line] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _numbered(self) -> "InstagramCarouselOutline":
        numbers = [slide.slide_number for slide in self.slides]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("slides must be numbered 1..n in order")
        return self


class FacebookAdaptation(_Base):
    format: Literal["facebook_post"] = "facebook_post"
    text: str = Field(min_length=1, max_length=2000)
    sources: list[Line] = Field(default_factory=list, max_length=10)
    caveats: list[Line] = Field(default_factory=list, max_length=20)


class XThread(_Base):
    format: Literal["x_thread"] = "x_thread"
    posts: list[Post] = Field(min_length=2, max_length=25)
    sources: list[Line] = Field(default_factory=list, max_length=10)


class ThreadsPost(_Base):
    format: Literal["threads_post"] = "threads_post"
    text: str = Field(min_length=1, max_length=500)
    sources: list[Line] = Field(default_factory=list, max_length=10)


class NewsletterDraft(_Base):
    format: Literal["newsletter_draft"] = "newsletter_draft"
    subject: str = Field(min_length=1, max_length=150)
    preheader: str = Field(default="", max_length=200)
    greeting: str = Field(default="Hello,", max_length=120)
    sections: list[Section] = Field(min_length=1, max_length=10)
    signoff: str = Field(default="", max_length=200)
    sources: list[Line] = Field(default_factory=list, max_length=20)
    caveats: list[Line] = Field(default_factory=list, max_length=20)


DRAFT_MODELS: dict[str, type[BaseModel]] = {
    "website_article": WebsiteArticle,
    "youtube_documentary": YouTubeDocumentaryScript,
    "youtube_shorts": YouTubeShortsScript,
    "linkedin_post": LinkedInPost,
    "linkedin_carousel": LinkedInCarouselOutline,
    "instagram_reel": InstagramReelScript,
    "instagram_carousel": InstagramCarouselOutline,
    "facebook_post": FacebookAdaptation,
    "x_thread": XThread,
    "threads_post": ThreadsPost,
    "newsletter_draft": NewsletterDraft,
}


def validate_draft(fmt: str, data: Any) -> dict[str, Any]:
    """Validate ``data`` against the contract for ``fmt``; return the normalised dict."""
    model = DRAFT_MODELS.get(str(fmt or ""))
    if model is None:
        raise FormatError(
            f"unknown format {fmt!r}; this build writes {', '.join(FORMATS)}"
        )
    if isinstance(data, BaseModel):
        data = data.model_dump()
    if not isinstance(data, dict):
        raise FormatError(f"{fmt} draft must be an object, got {type(data).__name__}")
    try:
        validated = model.model_validate(data)
    except ValidationError as exc:
        errors = [
            {
                "loc": ".".join(str(part) for part in error.get("loc", ())),
                "msg": str(error.get("msg", "invalid")),
                "type": str(error.get("type", "value_error")),
            }
            for error in exc.errors(include_url=False)
        ]
        first = errors[0] if errors else {"loc": "", "msg": "invalid"}
        where = f"{first['loc']}: " if first["loc"] else ""
        raise FormatError(f"{fmt} draft rejected — {where}{first['msg']}", errors=errors) from exc
    return validated.model_dump()


# ------------------------------------------------------------------ generation helpers


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _truncate(text: str, limit: int) -> str:
    clean = _text(text)
    if len(clean) <= limit:
        return clean
    cut = clean[: max(1, limit)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-—")[:limit].strip() or clean[:limit]


def _sentences(text: str) -> list[str]:
    clean = _text(text)
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?])\s+", clean)
    return [part.strip() for part in parts if part.strip()]


def _paragraphs(text: str) -> list[str]:
    clean = str(text or "").replace("\r\n", "\n").strip()
    if not clean:
        return []
    out: list[str] = []
    for block in re.split(r"\n\s*\n+|\n", clean):
        joined = " ".join(block.split())
        if joined:
            out.append(joined)
    return out


def _chunk_long(text: str, limit: int) -> list[str]:
    """Split ``text`` into pieces no longer than ``limit`` without inventing or dropping words."""
    clean = _text(text)
    if not clean:
        return []
    if len(clean) <= limit:
        return [clean]
    out: list[str] = []
    current = ""
    for sentence in _sentences(clean):
        if len(sentence) > limit:
            if current:
                out.append(current)
                current = ""
            piece = ""
            for word in sentence.split():
                candidate = (piece + " " + word).strip()
                if len(candidate) > limit and piece:
                    out.append(piece)
                    piece = word[:limit]
                else:
                    piece = candidate
            if piece:
                out.append(piece[:limit])
            continue
        candidate = (current + " " + sentence).strip()
        if len(candidate) > limit and current:
            out.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        out.append(current)
    return out


def _clean_list(values: Any, *, limit: int = 20) -> list[str]:
    out: list[str] = []
    if not isinstance(values, (list, tuple)):
        return out
    for item in values:
        text = _text(item)
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _sources(dossier: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for entry in dossier.get("priority_order") or []:
        if not isinstance(entry, dict):
            continue
        label = _text(entry.get("name") or entry.get("url"))
        if label and label.lower() not in seen:
            seen.add(label.lower())
            out.append(label[:500])
    for entry in dossier.get("primary_sources") or []:
        if not isinstance(entry, dict):
            continue
        label = _text(entry.get("name") or entry.get("url"))
        if label and label.lower() not in seen:
            seen.add(label.lower())
            out.append(label[:500])
    url = _text(dossier.get("url"))
    if url and url.lower() not in seen:
        seen.add(url.lower())
        out.append(url[:500])
    return out[:20]


_STOPWORDS = frozenset(
    "the and for with from that this into over after amid against court case cases says said "
    "will have been their they them its his her are was were has had not but you your our who "
    "what when where which while than then also more most new news under before between about "
    "today report reports".split()
)


def _hashtags(ctx: dict[str, Any], limit: int) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def add(word: str) -> None:
        if len(tags) >= limit:
            return
        word = re.sub(r"[^A-Za-z0-9]", "", word or "")
        if len(word) < 3:
            return
        tag = "#" + word[0].upper() + word[1:]
        if tag.lower() in seen:
            return
        seen.add(tag.lower())
        tags.append(tag[:40])

    for word in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", ctx.get("headline") or ""):
        if word.lower() in _STOPWORDS:
            continue
        add(word)
        if len(tags) >= limit:
            break
    for token in re.split(r"[-_\s]+", ctx.get("pillar_slug") or ""):
        if token.lower() in _STOPWORDS or len(token) < 4:
            continue
        add(token)
        if len(tags) >= limit:
            break
    return tags


def _context(brief: dict[str, Any], dossier: dict[str, Any] | None) -> dict[str, Any]:
    brief = brief or {}
    dossier = dossier or {}
    headline = _text(brief.get("headline")) or _text(dossier.get("title"))
    lead = _text(brief.get("lead"))
    what = _text(brief.get("what_happened"))
    body = _text(brief.get("body"))
    why = _text(brief.get("why_it_matters"))
    points = _clean_list(brief.get("key_points"), limit=10)
    caveats = _clean_list(brief.get("caveats"), limit=20)
    if not any((headline, lead, what, body, why, points)):
        raise FormatError("the editorial brief has no content to generate from")
    if not headline:
        seed = lead or what or body or why or (points[0] if points else "")
        headline = _truncate(_sentences(seed)[0] if seed else "", 200)
    if not lead:
        seed = what or body or why or headline
        lead = _truncate(_sentences(seed)[0] if seed else headline, 600)
    if not what and not body:
        what = lead
    if not body:
        body = what
    if not why:
        why = points[0] if points else (_sentences(what or body or lead)[-1] if (what or body or lead) else lead)

    dates = dossier.get("dates") if isinstance(dossier.get("dates"), dict) else {}
    dateline_bits: list[str] = []
    published = _text(dates.get("published_at"))
    event = _text(dates.get("event_date"))
    if published:
        dateline_bits.append("Published: " + published)
    if event:
        dateline_bits.append("Event date: " + event)
    dateline = " · ".join(dateline_bits)
    provisions = _clean_list(dossier.get("legal_provisions"), limit=10)
    cases = _clean_list(dossier.get("case_references"), limit=10)
    open_questions = _clean_list(dossier.get("unresolved_questions"), limit=10)
    contradictions = _clean_list(dossier.get("contradictions"), limit=10)
    dossier_paragraphs: list[str] = []
    if dateline:
        dossier_paragraphs.append(dateline + ".")
    if provisions:
        dossier_paragraphs.append("Legal provisions on record: " + "; ".join(provisions) + ".")
    if cases:
        dossier_paragraphs.append("Case references on record: " + "; ".join(cases) + ".")
    all_caveats = list(caveats)
    for question in open_questions:
        if len(all_caveats) >= 20:
            break
        all_caveats.append(f"Unresolved question: {question}")
    for contradiction in contradictions:
        if len(all_caveats) >= 20:
            break
        all_caveats.append(f"Contradiction on record: {contradiction}")

    return {
        "headline": headline,
        "lead": lead,
        "what": what,
        "body": body,
        "why": why,
        "points": points,
        "caveats": all_caveats[:20],
        "sources": _sources(dossier),
        "dossier_paragraphs": dossier_paragraphs,
        "provisions": provisions,
        "cases": cases,
        "open_questions": open_questions,
        "contradictions": contradictions,
        "pillar_slug": _text(dossier.get("pillar_slug") or brief.get("pillar_slug")),
    }


def _chunked_paragraphs(text: str, *, max_paragraphs: int = 12, max_len: int = 3000) -> list[str]:
    out: list[str] = []
    for block in _paragraphs(text):
        for chunk in _chunk_long(block, max_len):
            if chunk and chunk not in out:
                out.append(chunk)
            if len(out) >= max_paragraphs:
                return out
    return out


def _fit_scenes(
    blocks: list[tuple[str, str]], *, minimum: int, limit: int, label: str
) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for narration, note in blocks:
        for chunk in _chunk_long(narration, 2000):
            key = chunk.lower()
            if not chunk or key in seen:
                continue
            seen.add(key)
            out.append((chunk, _truncate(note, 500)))
    if len(out) < minimum:
        expanded: list[tuple[str, str]] = []
        seen = set()
        for narration, note in out:
            for sentence in _sentences(narration):
                key = sentence.lower()
                cut = sentence[:2000]
                if cut and key not in seen:
                    seen.add(key)
                    expanded.append((cut, note))
        out = expanded
    if len(out) < minimum:
        raise FormatError(
            f"the brief does not have enough material for {label} ({minimum} scenes minimum)"
        )
    if len(out) > limit:
        raise FormatError(f"the brief is too long for {label} (maximum {limit} scenes)")
    return out


# ----------------------------------------------------------------------------- builders


def _build_website(ctx: dict[str, Any]) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    what_paras = _chunked_paragraphs(ctx["what"])
    if what_paras:
        sections.append({"heading": "What happened", "paragraphs": what_paras})
    body_paras = [p for p in _chunked_paragraphs(ctx["body"]) if p not in what_paras]
    if body_paras:
        sections.append({"heading": "In detail", "paragraphs": body_paras[:12]})
    if ctx["dossier_paragraphs"]:
        sections.append(
            {
                "heading": "From the research dossier",
                "paragraphs": [_truncate(p, 3000) for p in ctx["dossier_paragraphs"][:12]],
            }
        )
    if not sections:
        sections.append({"heading": "What happened", "paragraphs": [_truncate(ctx["lead"], 3000)]})
    return {
        "headline": _truncate(ctx["headline"], 200),
        "standfirst": _truncate(ctx["lead"], 600),
        "sections": sections[:12],
        "key_points": [_truncate(p, 300) for p in ctx["points"][:10] if _truncate(p, 300)],
        "why_it_matters": _truncate(ctx["why"], 1200),
        "sources": ctx["sources"][:20],
        "caveats": [_truncate(c, 500) for c in ctx["caveats"][:20] if _truncate(c, 500)],
    }


def _scene_blocks(ctx: dict[str, Any]) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = [
        (ctx["lead"], "Opening title card with the working headline")
    ]
    what_paras = _paragraphs(ctx["what"])
    for paragraph in what_paras:
        blocks.append((paragraph, "Explainer graphic built from the brief (illustrative, not archive footage)"))
    for paragraph in _paragraphs(ctx["body"]):
        if paragraph not in what_paras:
            blocks.append((paragraph, "Supporting explainer graphic (illustrative, not archive footage)"))
    if ctx["why"]:
        blocks.append((ctx["why"], "Takeaway card"))
    if ctx["points"]:
        joined = " ".join(f"{i}. {point}" for i, point in enumerate(ctx["points"], 1))
        blocks.append(("Key points. " + joined, "On-screen list of key points"))
    if ctx["dossier_paragraphs"]:
        blocks.append((" ".join(ctx["dossier_paragraphs"]), "Document reference card"))
    if ctx["open_questions"]:
        blocks.append(
            ("Open questions on record: " + "; ".join(ctx["open_questions"]), "Open questions card")
        )
    return blocks


def _words(texts: list[str]) -> int:
    return sum(len(text.split()) for text in texts if text)


def _build_documentary(ctx: dict[str, Any]) -> dict[str, Any]:
    blocks = _fit_scenes(_scene_blocks(ctx), minimum=3, limit=24, label="a documentary script")
    scenes = [
        {"scene_number": index, "narration": narration, "visual_note": note}
        for index, (narration, note) in enumerate(blocks, 1)
    ]
    words = _words([scene["narration"] for scene in scenes])
    duration = max(30, min(3600, round(words / 2.5)))
    return {
        "title": _truncate(ctx["headline"], 200),
        "hook": _truncate(ctx["lead"], 600),
        "scenes": scenes,
        "closing": _truncate(ctx["why"], 1000),
        "sources": ctx["sources"][:20],
        "caveats": [_truncate(c, 500) for c in ctx["caveats"][:20] if _truncate(c, 500)],
        "estimated_duration_seconds": int(duration),
    }


def _short_blocks(ctx: dict[str, Any], labels: tuple[str, str]) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = [(ctx["lead"], "Vertical 9:16 frame; on-screen hook text")]
    beats = ctx["points"] if ctx["points"] else _sentences(ctx["what"])
    for beat in beats[:4]:
        blocks.append((beat, "Vertical 9:16 frame; caption on screen"))
    blocks.append((ctx["why"], "Vertical 9:16 frame; closing takeaway text"))
    return blocks


def _build_shorts(ctx: dict[str, Any]) -> dict[str, Any]:
    blocks = _fit_scenes(
        _short_blocks(ctx, ("hook", "beats")), minimum=2, limit=8, label="a Shorts script"
    )
    scenes = [
        {"scene_number": index, "narration": narration, "visual_note": note}
        for index, (narration, note) in enumerate(blocks, 1)
    ]
    words = _words([scene["narration"] for scene in scenes])
    duration = max(10, min(60, round(words / 2.8)))
    return {
        "title": _truncate(ctx["headline"], 200),
        "hook": _truncate(ctx["lead"], 600),
        "scenes": scenes,
        "cta": "Full explainer on MohithBrief.",
        "hashtags": _hashtags(ctx, 10),
        "estimated_duration_seconds": int(duration),
    }


def _build_reel(ctx: dict[str, Any]) -> dict[str, Any]:
    blocks = _fit_scenes(
        _short_blocks(ctx, ("hook", "beats")), minimum=2, limit=8, label="a Reel script"
    )
    scenes = [
        {"scene_number": index, "narration": narration, "visual_note": note}
        for index, (narration, note) in enumerate(blocks, 1)
    ]
    words = _words([scene["narration"] for scene in scenes])
    duration = max(10, min(90, round(words / 2.8)))
    return {
        "title": _truncate(ctx["headline"], 200),
        "hook": _truncate(ctx["lead"], 600),
        "scenes": scenes,
        "caption": _truncate(ctx["lead"], 2200),
        "hashtags": _hashtags(ctx, 10),
        "estimated_duration_seconds": int(duration),
    }


def _build_linkedin(ctx: dict[str, Any]) -> dict[str, Any]:
    parts = [ctx["lead"]]
    if ctx["what"] and ctx["what"] != ctx["lead"]:
        parts.append(ctx["what"])
    if ctx["points"]:
        parts.append("Key points:\n" + "\n".join(f"- {point}" for point in ctx["points"]))
    if ctx["why"]:
        parts.append(f"Why it matters: {ctx['why']}")
    seen: set[str] = set()
    unique: list[str] = []
    for part in parts:
        key = part.strip().lower()
        if part.strip() and key not in seen:
            seen.add(key)
            unique.append(part.strip())
    return {
        "text": _truncate("\n\n".join(unique), 3000),
        "hashtags": _hashtags(ctx, 5),
        "sources": ctx["sources"][:10],
        "caveats": [_truncate(c, 500) for c in ctx["caveats"][:20] if _truncate(c, 500)],
    }


def _build_carousel(ctx: dict[str, Any], *, max_slides: int, max_hashtags: int, label: str) -> dict[str, Any]:
    slides: list[dict[str, Any]] = [
        {
            "heading": _truncate(ctx["headline"], 140),
            "body": _truncate(ctx["lead"], 1000),
            "visual_note": "Cover slide",
        }
    ]
    chunks: list[str] = []
    for paragraph in _paragraphs(ctx["what"]):
        chunks.extend(_sentences(paragraph))
    for index, chunk in enumerate(chunks, 1):
        heading = "What happened" if len(chunks) == 1 else f"What happened ({index})"
        slides.append(
            {
                "heading": heading,
                "body": _truncate(chunk, 1000),
                "visual_note": "Text-led slide; no third-party imagery required",
            }
        )
    for index, point in enumerate(ctx["points"], 1):
        slides.append(
            {
                "heading": f"Key point {index}",
                "body": _truncate(point, 1000),
                "visual_note": "Text-led slide; no third-party imagery required",
            }
        )
    if ctx["why"]:
        slides.append(
            {"heading": "Why it matters", "body": _truncate(ctx["why"], 1000), "visual_note": "Takeaway slide"}
        )
    if ctx["dossier_paragraphs"]:
        slides.append(
            {
                "heading": "From the research dossier",
                "body": _truncate(" ".join(ctx["dossier_paragraphs"]), 1000),
                "visual_note": "Document reference slide",
            }
        )

    def dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            key = item["body"].strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

    slides = dedupe(slides)
    if len(slides) < 3:
        expanded: list[dict[str, Any]] = []
        for item in slides:
            for sentence in _sentences(item["body"]):
                expanded.append({**item, "body": _truncate(sentence, 1000)})
        slides = dedupe(expanded)
    if len(slides) < 3:
        raise FormatError(
            f"the brief does not have enough material for {label} (three slides minimum)"
        )
    slides = slides[:max_slides]
    numbered = [
        {"slide_number": index, **item} for index, item in enumerate(slides, 1)
    ]
    return {
        "title": _truncate(ctx["headline"], 200),
        "slides": numbered,
        "caption": _truncate(ctx["lead"], 2200),
        "hashtags": _hashtags(ctx, max_hashtags),
    }


def _build_facebook(ctx: dict[str, Any]) -> dict[str, Any]:
    parts = [ctx["lead"]]
    if ctx["what"] and ctx["what"] != ctx["lead"]:
        parts.append(ctx["what"])
    if ctx["why"] and ctx["why"] not in parts:
        parts.append(ctx["why"])
    return {
        "text": _truncate("\n\n".join(parts), 2000),
        "sources": ctx["sources"][:10],
        "caveats": [_truncate(c, 500) for c in ctx["caveats"][:20] if _truncate(c, 500)],
    }


def _build_x_thread(ctx: dict[str, Any]) -> dict[str, Any]:
    raw: list[str] = []
    raw.extend(_sentences(ctx["lead"]))
    raw.extend(_sentences(ctx["what"]))
    if ctx["body"] and ctx["body"] != ctx["what"]:
        raw.extend(_sentences(ctx["body"]))
    raw.extend(ctx["points"])
    raw.extend(_sentences(ctx["why"]))
    posts: list[str] = []
    seen: set[str] = set()
    for item in raw:
        for chunk in _chunk_long(item, 280):
            key = chunk.lower()
            if not chunk or key in seen:
                continue
            seen.add(key)
            posts.append(chunk)
        if len(posts) >= 25:
            break
    posts = posts[:25]
    if len(posts) < 2:
        words = " ".join(posts).split() if posts else []
        if len(words) >= 4:
            middle = len(words) // 2
            first = " ".join(words[:middle])[:280].strip()
            second = " ".join(words[middle:])[:280].strip()
            posts = [part for part in (first, second) if part]
    if len(posts) < 2:
        raise FormatError(
            "the brief does not have enough material for an X thread (two posts minimum)"
        )
    return {"posts": posts, "sources": ctx["sources"][:10]}


def _build_threads(ctx: dict[str, Any]) -> dict[str, Any]:
    parts = [ctx["lead"]]
    if ctx["what"] and ctx["what"] != ctx["lead"]:
        parts.append(ctx["what"])
    if ctx["why"] and ctx["why"] not in parts:
        parts.append(ctx["why"])
    return {"text": _truncate(" ".join(parts), 500), "sources": ctx["sources"][:10]}


def _build_newsletter(ctx: dict[str, Any]) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    if ctx["what"]:
        what_paras = _chunked_paragraphs(ctx["what"])
        if what_paras:
            sections.append({"heading": "What happened", "paragraphs": what_paras})
    if ctx["points"]:
        sections.append(
            {
                "heading": "Key points",
                "paragraphs": [_truncate(point, 3000) for point in ctx["points"][:12] if _truncate(point, 3000)],
            }
        )
    if ctx["why"]:
        why_paras = _chunked_paragraphs(ctx["why"])
        if why_paras:
            sections.append({"heading": "Why it matters", "paragraphs": why_paras})
    if ctx["dossier_paragraphs"]:
        sections.append(
            {
                "heading": "From the research dossier",
                "paragraphs": [_truncate(p, 3000) for p in ctx["dossier_paragraphs"][:12] if _truncate(p, 3000)],
            }
        )
    if not sections:
        sections.append({"heading": "Summary", "paragraphs": [_truncate(ctx["lead"], 3000)]})
    return {
        "subject": _truncate(ctx["headline"], 150),
        "preheader": _truncate(ctx["lead"], 200),
        "greeting": "Hello,",
        "sections": sections[:10],
        "signoff": "MohithBrief — Law. Technology. Business. Explained.",
        "sources": ctx["sources"][:20],
        "caveats": [_truncate(c, 500) for c in ctx["caveats"][:20] if _truncate(c, 500)],
    }


_BUILDERS: dict[str, Any] = {
    "website_article": _build_website,
    "youtube_documentary": _build_documentary,
    "youtube_shorts": _build_shorts,
    "linkedin_post": _build_linkedin,
    "linkedin_carousel": lambda ctx: _build_carousel(
        ctx, max_slides=12, max_hashtags=6, label="a LinkedIn carousel outline"
    ),
    "instagram_reel": _build_reel,
    "instagram_carousel": lambda ctx: _build_carousel(
        ctx, max_slides=10, max_hashtags=10, label="an Instagram carousel outline"
    ),
    "facebook_post": _build_facebook,
    "x_thread": _build_x_thread,
    "threads_post": _build_threads,
    "newsletter_draft": _build_newsletter,
}


def generate_draft(
    fmt: str, brief: dict[str, Any], dossier: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build and validate a draft for ``fmt`` from the brief + dossier only."""
    builder = _BUILDERS.get(str(fmt or ""))
    if builder is None:
        raise FormatError(f"unknown format {fmt!r}; this build writes {', '.join(FORMATS)}")
    ctx = _context(brief or {}, dossier)
    raw = builder(ctx)
    raw["format"] = fmt
    return validate_draft(fmt, raw)


# ----------------------------------------------------------------------------- rendering


def _render_sources(lines: list[str], label: str, items: list[str]) -> None:
    if items:
        lines.extend(["", label, ""] + [f"- {item}" for item in items])


def render_draft(fmt: str, payload: Any) -> str:
    """Plain-text rendering of a validated draft, used for copy, history, diff and coverage."""
    data = payload if isinstance(payload, dict) else payload.model_dump()
    data = validate_draft(fmt, data)
    lines: list[str] = []
    if fmt == "website_article":
        lines = [data["headline"], "", data["standfirst"]]
        for section in data["sections"]:
            lines.extend(["", section["heading"], ""])
            lines.extend(section["paragraphs"])
        if data["why_it_matters"]:
            lines.extend(["", "Why it matters", "", data["why_it_matters"]])
        if data["key_points"]:
            lines.extend(["", "Key points", ""] + [f"- {point}" for point in data["key_points"]])
        if data["caveats"]:
            lines.extend(["", "Caveats", ""] + [f"- {item}" for item in data["caveats"]])
        _render_sources(lines, "Sources", data["sources"])
    elif fmt == "youtube_documentary":
        lines = [data["title"], "", f"HOOK: {data['hook']}"]
        for scene in data["scenes"]:
            lines.extend(["", f"SCENE {scene['scene_number']}", scene["narration"]])
            if scene["visual_note"]:
                lines.append(f"[Visual: {scene['visual_note']}]")
        lines.extend(["", "CLOSING", data["closing"]])
        if data["caveats"]:
            lines.extend(["", "Caveats", ""] + [f"- {item}" for item in data["caveats"]])
        _render_sources(lines, "Sources", data["sources"])
        lines.extend(["", f"Estimated duration: {data['estimated_duration_seconds']}s"])
    elif fmt == "youtube_shorts":
        lines = [data["title"], "", f"HOOK: {data['hook']}"]
        for scene in data["scenes"]:
            lines.extend(["", f"BEAT {scene['scene_number']}", scene["narration"]])
            if scene["visual_note"]:
                lines.append(f"[Visual: {scene['visual_note']}]")
        lines.extend(["", f"CTA: {data['cta']}"])
        if data["hashtags"]:
            lines.append(" ".join(data["hashtags"]))
        lines.extend(["", f"Estimated duration: {data['estimated_duration_seconds']}s"])
    elif fmt == "instagram_reel":
        lines = [data["title"], "", f"HOOK: {data['hook']}"]
        for scene in data["scenes"]:
            lines.extend(["", f"BEAT {scene['scene_number']}", scene["narration"]])
            if scene["visual_note"]:
                lines.append(f"[Visual: {scene['visual_note']}]")
        lines.extend(["", "Caption", data["caption"]])
        if data["hashtags"]:
            lines.append(" ".join(data["hashtags"]))
        lines.extend(["", f"Estimated duration: {data['estimated_duration_seconds']}s"])
    elif fmt == "linkedin_post":
        lines = [data["text"]]
        if data["hashtags"]:
            lines.extend(["", " ".join(data["hashtags"])])
    elif fmt in ("linkedin_carousel", "instagram_carousel"):
        lines = [data["title"]]
        for slide in data["slides"]:
            lines.extend(
                ["", f"Slide {slide['slide_number']} — {slide['heading']}", slide["body"]]
            )
            if slide["visual_note"]:
                lines.append(f"[Visual: {slide['visual_note']}]")
        lines.extend(["", "Caption", data["caption"]])
        if data["hashtags"]:
            lines.append(" ".join(data["hashtags"]))
    elif fmt == "facebook_post":
        lines = [data["text"]]
        if data["caveats"]:
            lines.extend(["", "Caveats", ""] + [f"- {item}" for item in data["caveats"]])
    elif fmt == "x_thread":
        total = len(data["posts"])
        lines = [f"{index}/{total} {post}" for index, post in enumerate(data["posts"], 1)]
    elif fmt == "threads_post":
        lines = [data["text"]]
    elif fmt == "newsletter_draft":
        lines = [f"Subject: {data['subject']}"]
        if data["preheader"]:
            lines.append(f"Preheader: {data['preheader']}")
        if data["greeting"]:
            lines.extend(["", data["greeting"]])
        for section in data["sections"]:
            lines.extend(["", section["heading"], ""])
            lines.extend(section["paragraphs"])
        if data["signoff"]:
            lines.extend(["", data["signoff"]])
        if data["caveats"]:
            lines.extend(["", "Caveats", ""] + [f"- {item}" for item in data["caveats"]])
        _render_sources(lines, "Sources", data["sources"])
    return "\n".join(lines).strip()
