"""Instagram caption packs with locally drawn cards and a quality review.

A pack is generated only from a **published** brief. The flow is deliberately
sequential on this 8 GB host:

1. one DeepSeek call writes caption, hashtags, image prompt and alt text;
2. the local graphics engine draws up to four cards from the brief's own stored
   headline, figures and quotes (:func:`lexbrief.social.images.generate_images`)
   — no account, no quota, no network, ₹0;
3. one DeepSeek call reviews the caption and image prompt and scores relevance,
   quality and Instagram suitability from 1 to 10.

DeepSeek-R1 cannot see pixels. The review scores the *written* material plus
technical image metadata (count, dimensions, aspect); the operator always makes
the final visual choice in the panel. The limitation is stored with every
review rather than hidden.

``image_prompt`` survives as the description of the picture a caption implies. The
automated Perchance route that used to consume it is gone — it scripted past a human
check and never worked here — so the prompt is now what the owner pastes if they make a
picture by hand and adopt it with ``scripts\\creative.cmd incoming --apply``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

from lexbrief.config import Settings
from lexbrief.runlog import append_log
from lexbrief.social.common import (
    SocialError,
    clean_text,
    instagram_root,
    metric_summary,
    model_lock,
    now_iso,
    pack_slug,
    read_json,
    stamp,
    text_list,
    write_json,
)
from lexbrief.social.images import (
    IMAGE_COUNT,
    ImageError,
    generate_images,
    manual_note,
)
from lexbrief.storage.repo import Repository, connect

PROMPT_VERSION = "ig-v1"
MIN_CAPTION_WORDS = 90
MAX_CAPTION_WORDS = 160
CAPTION_SYSTEM = (
    "You are the social editor of LexBrief, a serious Indian legal, business and "
    "technology news desk. Write factual Instagram copy. Never invent facts, names, "
    "numbers or quotes. Return JSON only, with no commentary."
)
REVIEW_SYSTEM = (
    "You are a meticulous social-media quality reviewer. Judge only the supplied "
    "text and image metadata. Be strict and concrete: 5-6 is acceptable, 7-8 is "
    "good, 9-10 is exceptional; do not default to high scores. Return JSON only."
)


class InstagramError(SocialError):
    """An Instagram pack could not be generated."""


def _image_error(exc: Exception) -> tuple[str, str]:
    """Return a short operator-facing message and the raw engine detail.

    The cards are drawn here, so every reason the engine can give is a local one: the piece has no
    words to draw, memory is too tight to start a browser, the browser build is missing, or a render
    is already running. None of them mean "retry until a website cooperates", and none of them get a
    placeholder image instead. The manual route is named because it is the one way to get a different
    kind of picture into a pack, and it is the owner's own action.
    """
    raw = " ".join(str(exc).split())
    lowered = raw.lower()
    if "nothing to draw" in lowered or "no headline, no lead and no figures" in lowered:
        return (
            "The cards show this piece's own headline, figures and quotes, and this one has none "
            "worth drawing — so a card would be decoration. Fix or rewrite the brief, then click "
            f"Regenerate images. To add a picture made elsewhere: {manual_note()}",
            raw,
        )
    if "no content item" in lowered or "no brief" in lowered:
        return (
            "This pack has no stored piece to draw from, so no cards could be made. Approve the "
            "brief first; the panel only draws pictures for pieces that already exist.",
            raw,
        )
    if "mb free" in lowered or ("below the" in lowered and "floor" in lowered):
        return (
            "Not enough memory free to start the renderer, so the cards were deferred rather than "
            "attempted. Close other programs (an Ollama run holds most of this laptop) and click "
            "Regenerate images.",
            raw,
        )
    if "chromium build" in lowered or "playwright" in lowered:
        return (
            "The local renderer needs a headless Chromium build that is not on this machine. "
            "Installing it is an owner decision — "
            "`.venv\\Scripts\\python.exe -m playwright install chromium` — then click Regenerate "
            f"images. Meanwhile: {manual_note()}",
            raw,
        )
    if "already running" in lowered:
        return (
            "Another card is still rendering; one browser at a time on this host. Wait for it to "
            "finish, then click Regenerate images.",
            raw,
        )
    if "nothing was written" in lowered:
        return (
            "The pack asked for images without saying which piece they belong to, so nothing was "
            "generated. This is a bug in the caller, not a capacity problem.",
            raw,
        )
    return (f"No cards could be drawn: {raw}", raw)


def _key_points(row: dict[str, Any]) -> list[str]:
    raw = row.get("key_points_json") or row.get("key_points") or "[]"
    if isinstance(raw, list):
        return [clean_text(item, 220) for item in raw if clean_text(item)]
    try:
        payload = json.loads(str(raw))
    except ValueError:
        return []
    return text_list(payload, limit=8, item_limit=220)


def _brief_material(row: dict[str, Any]) -> str:
    points = "\n".join(f"- {point}" for point in _key_points(row))
    return "\n".join(
        part
        for part in (
            f"Headline: {clean_text(row.get('headline'), 300)}",
            f"Lead: {clean_text(row.get('lead'), 500)}",
            f"Key points:\n{points}" if points else "",
            f"Why it matters: {clean_text(row.get('why_it_matters'), 400)}",
            f"Domain: {clean_text(row.get('domain'), 40) or 'news'}",
        )
        if part
    )


def _caption_prompt(row: dict[str, Any]) -> str:
    return (
        "Write one Instagram post for this published news brief.\n\n"
        f"{_brief_material(row)}\n\n"
        "Rules:\n"
        "- caption: 90-160 words. First line is a strong, factual hook. Plain "
        "language. No emojis and no hashtags inside the caption.\n"
        "- hashtags: 8-12 tags, each starting with #, no spaces, a mix of broad "
        "and India-specific legal/business tags.\n"
        "- image_prompt: one paragraph for a text-to-image model. Editorial "
        "photograph or clean conceptual illustration, square composition, no "
        "text, no logos, no gavels, no identifiable real people, no violence. "
        "Use concrete objects and a setting that express the story's theme.\n"
        "- alt_text: at most 200 characters describing the intended image.\n"
        "- State nothing that is not in the brief above.\n\n"
        'Return exactly: {"caption": "...", "hashtags": ["#..."], '
        '"image_prompt": "...", "alt_text": "..."}'
    )


def _caption_words(caption: str) -> int:
    return len(str(caption or "").split())


def _caption_length_prompt(caption: str, words: int, row: dict[str, Any]) -> str:
    direction = "Expand it" if words < MIN_CAPTION_WORDS else "Tighten it"
    return (
        "Rewrite only the caption of this Instagram post.\n\n"
        f"{_brief_material(row)}\n\n"
        f"Current caption ({words} words):\n{caption}\n\n"
        f"{direction} to {MIN_CAPTION_WORDS}-{MAX_CAPTION_WORDS} words. Keep every "
        "fact from the brief and the current caption; add no new facts, names, "
        "numbers or quotes. Keep the first line a strong factual hook, use plain "
        "language, and include no emojis and no hashtags. "
        'Return exactly: {"caption": "..."}'
    )


def _normalise_hashtags(value: object) -> list[str]:
    tags: list[str] = []
    for item in value if isinstance(value, list) else []:
        tag = clean_text(item, 60)
        if not tag:
            continue
        tag = "#" + tag.lstrip("#").replace(" ", "")
        if len(tag) > 1 and tag not in tags:
            tags.append(tag)
    return tags[:12]


def _normalise_caption(payload: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    caption = clean_text(payload.get("caption"), 2200)
    if not caption:
        raise InstagramError("the model returned no caption")
    hashtags = _normalise_hashtags(payload.get("hashtags"))
    image_prompt = clean_text(payload.get("image_prompt"), 900)
    if not image_prompt:
        image_prompt = clean_text(
            f"Editorial square photograph illustrating: {row.get('headline')}. "
            f"{row.get('lead')} No text, no logos, no identifiable people.",
            900,
        )
    alt_text = clean_text(payload.get("alt_text"), 220) or clean_text(
        row.get("headline"), 200
    )
    return {
        "caption": caption,
        "hashtags": hashtags,
        "image_prompt": image_prompt,
        "alt_text": alt_text,
    }


def caption_markdown(pack: dict[str, Any]) -> str:
    tags = " ".join(pack.get("hashtags") or [])
    lines = [
        f"# Instagram pack — {pack.get('headline') or pack.get('brief_id')}",
        "",
        f"- Brief: `{pack.get('brief_id')}`",
        f"- Created: {pack.get('created_at')}",
        f"- Prompt version: {pack.get('prompt_version')}",
        "",
        "## Caption",
        "",
        str(pack.get("caption") or ""),
        "",
        tags,
        "",
        "## Alt text",
        "",
        str(pack.get("alt_text") or ""),
        "",
        "## Image prompt",
        "",
        str(pack.get("image_prompt") or ""),
        "",
    ]
    chosen = pack.get("chosen") or {}
    if chosen:
        lines += [f"Chosen image: `{chosen.get('image')}`", ""]
    return "\n".join(lines)


def _pack_dir(settings: Settings, brief_id: str, pack_stamp: str) -> Path:
    return instagram_root(settings) / pack_slug(brief_id) / pack_slug(pack_stamp)


def pack_id(brief_id: str, pack_stamp: str) -> str:
    return f"{pack_slug(brief_id)}/{pack_slug(pack_stamp)}"


def _split_pack_id(pack: str) -> tuple[str, str]:
    parts = [part for part in str(pack or "").split("/") if part]
    if len(parts) != 2:
        raise InstagramError("invalid Instagram pack id")
    return pack_slug(parts[0]), pack_slug(parts[1])


def load_pack(settings: Settings, pack: str) -> dict[str, Any]:
    brief_id, pack_stamp = _split_pack_id(pack)
    directory = _pack_dir(settings, brief_id, pack_stamp)
    data = read_json(directory / "pack.json")
    data["pack_id"] = pack_id(brief_id, pack_stamp)
    data["directory"] = str(directory)
    data["images"] = [
        item for item in data.get("images") or [] if isinstance(item, dict)
    ]
    data["review"] = {}
    data["chosen"] = {}
    review_path = directory / "review.json"
    if review_path.exists():
        try:
            data["review"] = read_json(review_path)
        except SocialError:
            data["review"] = {}
    chosen_path = directory / "chosen.json"
    if chosen_path.exists():
        try:
            data["chosen"] = read_json(chosen_path)
        except SocialError:
            data["chosen"] = {}
    data["ready_dir"] = str(directory / "ready")
    data["ready_exists"] = (directory / "ready").is_dir()
    data["posted"] = {}
    posted_path = directory / "posted.json"
    if posted_path.exists():
        try:
            data["posted"] = read_json(posted_path)
        except SocialError:
            data["posted"] = {}
    return data


def list_packs(
    settings: Settings, *, brief_id: str | None = None
) -> list[dict[str, Any]]:
    root = instagram_root(settings)
    if not root.exists():
        return []
    pattern = f"{pack_slug(brief_id)}/*/pack.json" if brief_id else "*/*/pack.json"
    packs: list[dict[str, Any]] = []
    for path in root.glob(pattern):
        try:
            data = read_json(path)
        except SocialError:
            continue
        data["pack_id"] = f"{path.parent.parent.name}/{path.parent.name}"
        data["directory"] = str(path.parent)
        review_path = path.parent / "review.json"
        if review_path.exists():
            try:
                data["review"] = read_json(review_path)
            except SocialError:
                pass
        chosen_path = path.parent / "chosen.json"
        data["chosen"] = {}
        if chosen_path.exists():
            try:
                data["chosen"] = read_json(chosen_path)
            except SocialError:
                pass
        data["ready_exists"] = (path.parent / "ready").is_dir()
        data["posted"] = {}
        posted_path = path.parent / "posted.json"
        if posted_path.exists():
            try:
                data["posted"] = read_json(posted_path)
            except SocialError:
                data["posted"] = {}
        packs.append(data)
    packs.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return packs


def _new_directory(settings: Settings, brief_id: str) -> Path:
    base = instagram_root(settings) / pack_slug(brief_id)
    candidate = stamp()
    directory = base / candidate
    suffix = 1
    while directory.exists():
        directory = base / f"{candidate}-{suffix}"
        suffix += 1
    directory.mkdir(parents=True, exist_ok=False)
    return directory


def generate_pack(
    settings: Settings,
    repo: Repository,
    brief_id: str,
    *,
    images: bool = True,
    image_count: int = IMAGE_COUNT,
    client: Any | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create caption, images and review for one published brief."""
    row = repo.get_brief(brief_id) or repo.resolve_brief(brief_id)
    if row is None:
        raise InstagramError(f"no brief for {brief_id}")
    if row.get("status") != "ok" or row.get("publish_status") != "published":
        raise InstagramError("only published briefs can feed social packs")
    brief_id = str(row["brief_id"])
    directory = _new_directory(settings, brief_id)
    progress = on_progress or (lambda _message: None)

    progress("writing caption (one model call)")
    if client is None:
        from lexbrief.ai.gateway import model_client

        client = model_client(settings, agent="social", stage="caption")
    try:
        client.ensure_ready()
        with model_lock(settings, label="social pack generation"):
            result = client.generate_json(
                _caption_prompt(row),
                system=CAPTION_SYSTEM,
                num_predict=600,
                attempts=2,
                stage="caption",
                item_id=brief_id,
                brief_id=brief_id,
            )
        content = _normalise_caption(result.payload, row)
        words = _caption_words(content["caption"])
        if words < MIN_CAPTION_WORDS or words > MAX_CAPTION_WORDS:
            # One bounded rewrite keeps the pack usable without a manual edit.
            progress(
                f"caption is {words} words; rewriting to "
                f"{MIN_CAPTION_WORDS}-{MAX_CAPTION_WORDS}"
            )
            try:
                with model_lock(settings, label="social caption rewrite"):
                    rewritten = client.generate_json(
                        _caption_length_prompt(content["caption"], words, row),
                        system=CAPTION_SYSTEM,
                        num_predict=600,
                        attempts=2,
                        stage="caption-rewrite",
                        item_id=brief_id,
                        brief_id=brief_id,
                    )
                candidate = clean_text(rewritten.payload.get("caption"), 2200)
            except Exception:
                candidate = ""
            if candidate:
                candidate_words = _caption_words(candidate)
                if MIN_CAPTION_WORDS <= candidate_words <= MAX_CAPTION_WORDS:
                    content = {**content, "caption": candidate}
                    result = rewritten
                    words = candidate_words
            append_log(
                settings,
                "social",
                f"instagram caption length {words} words",
            )
    except Exception:
        # Do not leave an empty pack directory behind when the caption fails.
        shutil.rmtree(directory, ignore_errors=True)
        raise
    pack = {
        "pack_id": f"{pack_slug(brief_id)}/{directory.name}",
        "brief_id": brief_id,
        "event_id": row.get("event_id"),
        "headline": clean_text(row.get("headline"), 300),
        "prompt_version": PROMPT_VERSION,
        "model": settings.model,
        "created_at": now_iso(),
        "caption": content["caption"],
        "hashtags": content["hashtags"],
        "image_prompt": content["image_prompt"],
        "alt_text": content["alt_text"],
        "metrics": metric_summary(result),
        "images": [],
        "status": "caption_ready",
    }
    write_json(directory / "pack.json", pack)
    (directory / "caption.md").write_text(caption_markdown(pack), encoding="utf-8")
    append_log(
        settings,
        "social",
        f"instagram caption {pack['pack_id']} words={len(content['caption'].split())}",
    )

    if images:
        try:
            generated = generate_images(
                repo.conn,
                directory / "images",
                brief_id=brief_id,
                count=max(1, min(int(image_count or IMAGE_COUNT), 4)),
                settings=settings,
                on_progress=progress,
            )
        except ImageError as exc:
            message, detail = _image_error(exc)
            pack["status"] = "image_failed"
            pack["error"] = message
            pack["error_detail"] = detail
            write_json(directory / "pack.json", pack)
            append_log(
                settings,
                "social",
                f"instagram images failed {pack['pack_id']}: {detail}",
            )
        else:
            pack["images"] = generated
            pack["status"] = "images_ready"
            write_json(directory / "pack.json", pack)
            append_log(
                settings,
                "social",
                f"instagram images {pack['pack_id']} count={len(generated)}",
            )
            try:
                review = review_pack(settings, pack["pack_id"], client=client)
                pack["review"] = review
                pack["status"] = "reviewed"
            except Exception as exc:  # a review failure must not discard images
                pack["error"] = f"review failed: {exc}"
                pack["status"] = "review_failed"
            write_json(directory / "pack.json", pack)

    append_log(settings, "social", f"instagram pack {pack['pack_id']} {pack['status']}")
    return load_pack(settings, pack["pack_id"])


def review_pack(
    settings: Settings, pack: str, *, client: Any | None = None
) -> dict[str, Any]:
    """Score caption, prompt and image metadata. One model call."""
    brief_id, _stamp = _split_pack_id(pack)
    directory = _pack_dir(settings, brief_id, _stamp)
    data = read_json(directory / "pack.json")
    image_meta = [item for item in data.get("images") or [] if isinstance(item, dict)]
    technical = _technical_score(image_meta)
    if client is None:
        from lexbrief.ai.gateway import model_client

        client = model_client(settings, agent="editor", stage="pack-review")
    prompt = (
        "Review this Instagram pack for a serious Indian news brief.\n\n"
        f"Headline: {clean_text(data.get('headline'), 300)}\n"
        f"Caption: {clean_text(data.get('caption'), 2200)}\n"
        f"Caption length: {_caption_words(data.get('caption'))} words "
        f"(target {MIN_CAPTION_WORDS}-{MAX_CAPTION_WORDS}).\n"
        f"Hashtags: {' '.join(data.get('hashtags') or [])}\n"
        f"Alt text: {clean_text(data.get('alt_text'), 220)}\n"
        f"Image prompt: {clean_text(data.get('image_prompt'), 900)}\n"
        f"Images: {technical['count']} file(s); "
        f"{technical['summary']}\n\n"
        "Score each from 1 (bad) to 10 (excellent):\n"
        "- relevance: caption/prompt stay on the headline and invent nothing;\n"
        "- quality: the image prompt is specific, safe and visually strong;\n"
        "- instagram_suitability: hook, length, hashtags and alt text fit Instagram.\n"
        "List concrete problems (empty list if none).\n"
        'Return exactly: {"relevance": 0, "quality": 0, '
        '"instagram_suitability": 0, "problems": ["..."], '
        '"verdict": "publish" or "revise"}'
    )
    with model_lock(settings, label="social quality review"):
        result = client.generate_json(
            prompt,
            system=REVIEW_SYSTEM,
            num_predict=350,
            attempts=2,
            stage="pack-review",
            item_id=brief_id,
            brief_id=brief_id,
        )
    payload = result.payload
    scores = {
        key: _score(payload.get(key))
        for key in ("relevance", "quality", "instagram_suitability")
    }
    problems = text_list(payload.get("problems"), limit=8, item_limit=240)
    words = _caption_words(data.get("caption"))
    length_ok = MIN_CAPTION_WORDS <= words <= MAX_CAPTION_WORDS
    if not length_ok:
        problems.insert(
            0,
            f"caption is {words} words; target is "
            f"{MIN_CAPTION_WORDS}-{MAX_CAPTION_WORDS}",
        )
    review = {
        "pack_id": f"{brief_id}/{_stamp}",
        "created_at": now_iso(),
        "prompt_version": PROMPT_VERSION,
        "model": settings.model,
        "scores": scores,
        "average": round(sum(scores.values()) / len(scores), 1),
        "problems": problems,
        "verdict": "publish"
        if str(payload.get("verdict")).lower() == "publish"
        and min(scores.values()) >= 7
        and length_ok
        else "revise",
        "technical": technical,
        "per_image": _image_checks(image_meta),
        "method": "text-and-metadata",
        "limitation": (
            "DeepSeek-R1 cannot inspect pixels; relevance/quality/suitability "
            "score the written pack plus image metadata. Check the images by eye."
        ),
        "metrics": metric_summary(result),
    }
    write_json(directory / "review.json", review)
    append_log(
        settings,
        "social",
        f"instagram review {review['pack_id']} avg={review['average']} "
        f"verdict={review['verdict']}",
    )
    return review


def _score(value: object) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, number))


def _wanted_shape(item: dict[str, Any]) -> tuple[float, str]:
    """The ratio this image is meant to have, and what to call it.

    A pack now carries a square feed card, a wide header and a 9:16 story frame, each drawn at its
    slot's own size. Judging a story card against a square rule would tell the owner their correct
    picture is defective, so the expectation travels with the image from the template that made it.
    An image that says nothing about its slot — an adopted photo, an older pack — keeps the square
    assumption the Instagram grid has always wanted.
    """
    declared = item.get("expected") or []
    try:
        width, height = int(declared[0]), int(declared[1])
    except (IndexError, TypeError, ValueError):
        return 1.0, "square"
    if width <= 0 or height <= 0:
        return 1.0, "square"
    return width / height, f"{width}x{height}"


def _shape_is_wrong(item: dict[str, Any]) -> bool:
    width = int(item.get("width") or 0)
    height = int(item.get("height") or 0)
    if not width or not height:
        return False
    want, _label = _wanted_shape(item)
    return abs(width / height - want) > 0.05 * want


def _image_checks(images: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per-image technical checks. Visual merit still needs a human eye."""
    checks: dict[str, dict[str, Any]] = {}
    for item in images:
        name = str(item.get("name") or "")
        if not name:
            continue
        width = int(item.get("width") or 0)
        height = int(item.get("height") or 0)
        size = int(item.get("bytes") or 0)
        score = 10
        notes: list[str] = []
        if not width or not height:
            score -= 4
            notes.append("unknown dimensions")
        else:
            smallest = min(width, height)
            if smallest < 700:
                score -= 3
                notes.append(f"small ({smallest}px)")
            if _shape_is_wrong(item):
                score -= 2
                want, label = _wanted_shape(item)
                notes.append(
                    "not square" if label == "square" else f"not the {label} shape it was drawn for"
                )
        if size and size < 40_000:
            score -= 2
            notes.append("small file; possible low detail")
        checks[name] = {"score": max(1, min(10, score)), "notes": notes}
    return checks


def _technical_score(images: list[dict[str, Any]]) -> dict[str, Any]:
    if not images:
        return {
            "count": 0,
            "score": 0,
            "summary": "no images captured",
            "issues": ["no images"],
        }
    issues: list[str] = []
    widths = [int(item.get("width") or 0) for item in images]
    heights = [int(item.get("height") or 0) for item in images]
    smallest = min(min(w, h) for w, h in zip(widths, heights) if w and h) if any(widths) else 0
    if len(images) < 2:
        issues.append("fewer than two images to choose from")
    if smallest and smallest < 700:
        issues.append(f"small image ({smallest}px)")
    wrong_shape = any(_shape_is_wrong(item) for item in images)
    if wrong_shape:
        issues.append("an image does not match the shape of its slot")
    score = 6
    score += 2 if len(images) >= 2 else 0
    score += 1 if smallest >= 700 or smallest == 0 else 0
    score -= 2 if wrong_shape else 0
    summary = (
        f"{len(images)} image(s)"
        + (f", smallest {smallest}px" if smallest else "")
        + (f", {widths[0]}x{heights[0]}" if widths and heights else "")
    )
    return {
        "count": len(images),
        "score": max(1, min(10, score)),
        "summary": summary,
        "issues": issues,
    }


def choose_image(settings: Settings, pack: str, image_name: str) -> dict[str, Any]:
    brief_id, pack_stamp = _split_pack_id(pack)
    directory = _pack_dir(settings, brief_id, pack_stamp)
    data = read_json(directory / "pack.json")
    image_name = Path(str(image_name or "")).name
    allowed = {str(item.get("name")) for item in data.get("images") or []}
    if image_name not in allowed:
        raise InstagramError("unknown image for this pack")
    chosen = {
        "pack_id": f"{brief_id}/{pack_stamp}",
        "image": image_name,
        "path": str(directory / "images" / image_name),
        "caption": data.get("caption"),
        "hashtags": data.get("hashtags"),
        "image_prompt": data.get("image_prompt"),
        "chosen_at": now_iso(),
    }
    write_json(directory / "chosen.json", chosen)
    append_log(settings, "social", f"instagram choose {chosen['pack_id']} {image_name}")
    try:
        chosen["ready_dir"] = str(build_ready_pack(settings, f"{brief_id}/{pack_stamp}"))
    except InstagramError:
        # A missing image file must not discard the choice itself.
        chosen["ready_dir"] = ""
    return chosen


def _ready_metadata(data: dict[str, Any], image_name: str, post_name: str) -> str:
    review = data.get("review") or {}
    scores = review.get("scores") or {}
    lines = [
        f"LexBrief Instagram pack — {data.get('headline') or data.get('brief_id')}",
        f"Brief: {data.get('brief_id')}",
        f"Pack: {data.get('pack_id')}",
        f"Created: {data.get('created_at')}",
        f"Chosen image: {image_name} (saved here as {post_name})",
        "",
        "Review scores (DeepSeek scores text + metadata, not pixels):",
        f"  relevance: {scores.get('relevance', '-')}/10",
        f"  quality: {scores.get('quality', '-')}/10",
        f"  instagram_suitability: {scores.get('instagram_suitability', '-')}/10",
        f"  average: {review.get('average', '-')}/10",
        f"  verdict: {review.get('verdict', 'not reviewed')}",
        "",
        "Alt text:",
        f"  {data.get('alt_text') or ''}",
        "",
        "Manual upload: copy caption.txt and hashtags.txt into Instagram, attach "
        f"{post_name}, and paste the alt text. Nothing is posted automatically.",
        "",
    ]
    return "\n".join(lines)


def build_ready_pack(settings: Settings, pack: str) -> Path:
    """Write the ready-to-post folder for a pack that has a chosen image.

    The folder holds ``caption.txt``, ``hashtags.txt``, the chosen image renamed
    to ``post.<ext>`` and a short ``metadata.txt``. Nothing is uploaded; the
    operator copies the text and attaches the image by hand.
    """
    data = load_pack(settings, pack)
    image_name = str((data.get("chosen") or {}).get("image") or "")
    if not image_name:
        raise InstagramError("choose an image before building the ready folder")
    directory = Path(data["directory"])
    source = directory / "images" / image_name
    if not source.is_file():
        raise InstagramError("the chosen image file is missing; regenerate images")
    ready = directory / "ready"
    if ready.exists():
        shutil.rmtree(ready)
    ready.mkdir(parents=True)
    (ready / "caption.txt").write_text(
        str(data.get("caption") or "").strip() + "\n", encoding="utf-8"
    )
    (ready / "hashtags.txt").write_text(
        " ".join(data.get("hashtags") or []) + "\n", encoding="utf-8"
    )
    target = ready / f"post{source.suffix.lower() or '.jpg'}"
    shutil.copyfile(source, target)
    (ready / "metadata.txt").write_text(
        _ready_metadata(data, image_name, target.name), encoding="utf-8"
    )
    append_log(settings, "social", f"instagram ready {data['pack_id']} -> {ready}")
    return ready


def mark_posted(
    settings: Settings, pack: str, *, actor: str = "cli"
) -> dict[str, Any]:
    """Record that the operator posted this pack by hand. Tracking only.

    This writes ``posted.json`` and a social-log line; it never contacts
    Instagram. Marking again simply refreshes the timestamp.
    """
    data = load_pack(settings, pack)
    if not (data.get("chosen") or {}).get("image"):
        raise InstagramError("choose an image before marking a pack as posted")
    directory = Path(data["directory"])
    posted = {
        "pack_id": data["pack_id"],
        "brief_id": data.get("brief_id"),
        "posted_at": now_iso(),
        "actor": actor,
    }
    write_json(directory / "posted.json", posted)
    append_log(settings, "social", f"instagram posted {data['pack_id']} by {actor}")
    return posted


def regenerate_images(
    settings: Settings,
    pack: str,
    *,
    image_count: int = IMAGE_COUNT,
    client: Any | None = None,
    repo: Repository | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Re-render the cards for an existing caption and review them again.

    ``repo`` is optional because the panel already holds one per request while a job or the CLI does
    not. Without it this opens the pipeline's own database just for the draw and closes it again —
    cards come from stored rows, so there is no version of this function that needs no connection.
    """
    brief_id, pack_stamp = _split_pack_id(pack)
    directory = _pack_dir(settings, brief_id, pack_stamp)
    data = read_json(directory / "pack.json")
    images_dir = directory / "images"
    if images_dir.exists():
        shutil.rmtree(images_dir)
    (directory / "chosen.json").unlink(missing_ok=True)
    (directory / "review.json").unlink(missing_ok=True)
    (directory / "posted.json").unlink(missing_ok=True)
    if (directory / "ready").exists():
        shutil.rmtree(directory / "ready")
    connection = repo.conn if repo is not None else connect(settings.database_file)
    owns_connection = repo is None
    try:
        generated = generate_images(
            connection,
            images_dir,
            brief_id=str(data.get("brief_id") or brief_id),
            count=max(1, min(int(image_count or IMAGE_COUNT), 4)),
            settings=settings,
            on_progress=on_progress,
        )
    except ImageError as exc:
        message, detail = _image_error(exc)
        data["images"] = []
        data["status"] = "image_failed"
        data["error"] = message
        data["error_detail"] = detail
        write_json(directory / "pack.json", data)
        append_log(
            settings,
            "social",
            f"instagram regenerate failed {brief_id}/{pack_stamp}: {detail}",
        )
        raise InstagramError(message) from exc
    finally:
        # The connection was borrowed for the draw only: the review below is a model call and the
        # pack files are plain writes, so nothing after this point needs it open.
        if owns_connection:
            connection.close()
    data["images"] = generated
    data["status"] = "images_ready"
    data.pop("error", None)
    data.pop("error_detail", None)
    write_json(directory / "pack.json", data)
    try:
        review = review_pack(settings, f"{brief_id}/{pack_stamp}", client=client)
        data["review"] = review
        data["status"] = "reviewed"
    except Exception as exc:
        data["error"] = f"review failed: {exc}"
        data["status"] = "review_failed"
    write_json(directory / "pack.json", data)
    append_log(
        settings,
        "social",
        f"instagram regenerate {brief_id}/{pack_stamp} count={len(generated)}",
    )
    return load_pack(settings, f"{brief_id}/{pack_stamp}")


def delete_pack(settings: Settings, pack: str) -> None:
    brief_id, pack_stamp = _split_pack_id(pack)
    directory = _pack_dir(settings, brief_id, pack_stamp)
    if not directory.exists():
        raise InstagramError("pack does not exist")
    shutil.rmtree(directory)
    parent = directory.parent
    try:
        if not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    append_log(settings, "social", f"instagram delete {brief_id}/{pack_stamp}")
