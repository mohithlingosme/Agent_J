"""Weekly YouTube package from the best published briefs.

One DeepSeek-R1 call produces a long-form script outline (hook, chapters with
talking points, outro), three title options, a description, tags and a thumbnail
idea. The pack is exported as Markdown; nothing is uploaded.

The 2048-token context and ~1200-token output ceiling on the 8 GB host produce a
compact script (roughly 700 words). That is the hardware limit, so the panel
labels it a working draft rather than a full narration.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from lexbrief.config import Settings
from lexbrief.runlog import append_log
from lexbrief.social.common import (
    SocialError,
    clean_text,
    metric_summary,
    model_lock,
    now_iso,
    pack_slug,
    read_json,
    text_list,
    write_json,
    youtube_root,
)
from lexbrief.storage.repo import Repository

PROMPT_VERSION = "yt-v1"
MAX_BRIEFS = 4
DEFAULT_LIMIT = 4
RECENT_DAYS = 7
SYSTEM = (
    "You are the video editor of LexBrief, a serious Indian legal, business and "
    "technology news desk. Write a factual YouTube script from the supplied "
    "briefs. Never invent facts, names, numbers or quotes. Return JSON only."
)


class YouTubeError(SocialError):
    """A YouTube pack could not be generated."""


def _published_at(row: dict[str, Any]) -> str:
    return str(row.get("published_at") or row.get("created_at") or "")


def select_briefs(
    repo: Repository,
    *,
    limit: int = DEFAULT_LIMIT,
    recent_days: int = RECENT_DAYS,
    brief_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Published briefs for the pack, newest and multi-source first."""
    if brief_ids:
        selected: list[dict[str, Any]] = []
        for identifier in brief_ids:
            row = repo.get_brief(identifier) or repo.resolve_brief(identifier)
            if row is None:
                raise YouTubeError(f"no brief for {identifier}")
            if row.get("status") != "ok" or row.get("publish_status") != "published":
                raise YouTubeError("only published briefs can feed a YouTube pack")
            if row["brief_id"] not in {item["brief_id"] for item in selected}:
                selected.append(row)
        return selected[:MAX_BRIEFS]
    rows = repo.list_published(limit=100)
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=max(1, recent_days))
    ).isoformat(timespec="seconds")
    recent = [row for row in rows if _published_at(row) >= cutoff]
    pool = recent or rows
    pool.sort(
        key=lambda row: (
            1 if int(row.get("source_count") or 0) >= 2 else 0,
            _published_at(row),
        ),
        reverse=True,
    )
    return pool[: max(1, min(int(limit or DEFAULT_LIMIT), MAX_BRIEFS))]


def _key_points(row: dict[str, Any]) -> list[str]:
    raw = row.get("key_points_json") or "[]"
    if isinstance(raw, list):
        return [clean_text(item, 200) for item in raw if clean_text(item)]
    try:
        payload = json.loads(str(raw))
    except ValueError:
        return []
    return text_list(payload, limit=6, item_limit=200)


def _brief_digest(row: dict[str, Any]) -> str:
    points = "; ".join(_key_points(row))
    return (
        f"- Headline: {clean_text(row.get('headline'), 240)}\n"
        f"  Lead: {clean_text(row.get('lead'), 360)}\n"
        f"  Why it matters: {clean_text(row.get('why_it_matters'), 280)}\n"
        f"  Key points: {points[:600]}\n"
        f"  Sources: {int(row.get('source_count') or 0)}; "
        f"date: {str(row.get('event_date') or '')[:10]}"
    )


def _script_prompt(rows: list[dict[str, Any]], week_label: str) -> str:
    digests = "\n".join(_brief_digest(row) for row in rows)
    return (
        f"Create a YouTube pack for the week of {week_label} from these "
        f"published LexBrief briefs:\n\n{digests}\n\n"
        "Rules:\n"
        "- title_options: exactly 3 factual titles, each at most 70 characters, "
        "no clickbait, no all-caps.\n"
        "- hook: 2-3 sentences that state the stakes without exaggeration.\n"
        "- chapters: 3-5 chapters, each with a short title and 3-5 talking points "
        "drawn only from the briefs. This is an outline for narration.\n"
        "- outro: 2-3 sentences, no fabricated calls to action.\n"
        "- description: 80-140 words, plain text.\n"
        "- tags: 8-12 short tags without '#'.\n"
        "- thumbnail_idea: one sentence, text-free visual concept.\n\n"
        'Return exactly: {"title_options": ["..."], "hook": "...", '
        '"chapters": [{"title": "...", "talking_points": ["..."]}], '
        '"outro": "...", "description": "...", "tags": ["..."], '
        '"thumbnail_idea": "..."}'
    )


def _normalise(payload: dict[str, Any]) -> dict[str, Any]:
    titles = text_list(payload.get("title_options"), limit=3, item_limit=90)
    if not titles:
        raise YouTubeError("the model returned no title options")
    hook = clean_text(payload.get("hook"), 900)
    outro = clean_text(payload.get("outro"), 900)
    if not hook or not outro:
        raise YouTubeError("the model returned an incomplete script")
    chapters: list[dict[str, Any]] = []
    for item in payload.get("chapters") or []:
        if not isinstance(item, dict):
            continue
        title = clean_text(item.get("title"), 120)
        points = text_list(item.get("talking_points"), limit=6, item_limit=240)
        if title and points:
            chapters.append({"title": title, "talking_points": points})
    if not chapters:
        raise YouTubeError("the model returned no chapters")
    description = clean_text(payload.get("description"), 1400)
    if not description:
        raise YouTubeError("the model returned no description")
    if description[-1] not in ".!?\"')":
        raise YouTubeError(
            "the model returned a truncated description; generate again"
        )
    tags = text_list(payload.get("tags"), limit=12, item_limit=40)
    if not tags:
        raise YouTubeError("the model returned no tags; generate again")
    return {
        "title_options": titles,
        "hook": hook,
        "chapters": chapters[:5],
        "outro": outro,
        "description": description,
        "tags": tags,
        "thumbnail_idea": clean_text(payload.get("thumbnail_idea"), 240),
    }


def week_label(when: datetime | None = None) -> str:
    moment = when or datetime.now(timezone.utc)
    year, week, _ = moment.isocalendar()
    return f"{year}-W{week:02d}"


def script_markdown(pack: dict[str, Any]) -> str:
    lines = [
        f"# YouTube pack — {pack.get('week')}",
        "",
        f"- Generated: {pack.get('created_at')}",
        f"- Model: {pack.get('model')} (prompt {pack.get('prompt_version')})",
        f"- Briefs: {', '.join(pack.get('source_brief_ids') or [])}",
        "",
        "## Title options",
        "",
    ]
    lines += [f"{index}. {title}" for index, title in enumerate(pack.get("title_options") or [], 1)]
    lines += ["", "## Hook", "", str(pack.get("hook") or ""), ""]
    for index, chapter in enumerate(pack.get("chapters") or [], 1):
        lines += [f"## Chapter {index}: {chapter.get('title')}", ""]
        lines += [f"- {point}" for point in chapter.get("talking_points") or []]
        lines.append("")
    lines += [
        "## Outro",
        "",
        str(pack.get("outro") or ""),
        "",
        "## Description",
        "",
        str(pack.get("description") or ""),
        "",
        f"Tags: {', '.join(pack.get('tags') or [])}",
        "",
        "## Thumbnail idea",
        "",
        str(pack.get("thumbnail_idea") or ""),
        "",
    ]
    return "\n".join(lines)


def _new_directory(settings: Settings, label: str) -> Path:
    base = youtube_root(settings)
    directory = base / pack_slug(label)
    suffix = 1
    candidate = directory
    while candidate.exists():
        candidate = base / f"{pack_slug(label)}-{suffix}"
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def generate_weekly_pack(
    settings: Settings,
    repo: Repository,
    *,
    brief_ids: list[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    label: str | None = None,
    client: Any | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Select published briefs, make one model call and write the pack."""
    rows = select_briefs(repo, limit=limit, brief_ids=brief_ids)
    if not rows:
        raise YouTubeError(
            "no published briefs yet; approve at least one brief before making a pack"
        )
    label = pack_slug(label) if label else week_label()
    directory = _new_directory(settings, label)
    progress = on_progress or (lambda _message: None)
    if client is None:
        from lexbrief.ai.gateway import model_client

        client = model_client(settings, agent="social", stage="video-script")
    client.ensure_ready()
    progress(f"writing script outline from {len(rows)} brief(s) (one model call)")
    try:
        with model_lock(settings, label="YouTube pack generation"):
            result = client.generate_json(
                _script_prompt(rows, label),
                system=SYSTEM,
                num_predict=settings.ollama_max_predict_brief,
                attempts=2,
                stage="video-script",
                item_id=label,
                prompt_version=PROMPT_VERSION,
            )
        content = _normalise(result.payload)
    except Exception:
        # Do not leave an empty pack directory behind when the model fails.
        shutil.rmtree(directory, ignore_errors=True)
        raise
    pack = {
        "week": label,
        "pack_name": directory.name,
        "created_at": now_iso(),
        "prompt_version": PROMPT_VERSION,
        "model": settings.model,
        "source_brief_ids": [str(row["brief_id"]) for row in rows],
        "source_headlines": [clean_text(row.get("headline"), 240) for row in rows],
        "metrics": metric_summary(result),
        "status": "ready",
        **content,
    }
    write_json(directory / "pack.json", pack)
    (directory / "script.md").write_text(script_markdown(pack), encoding="utf-8")
    (directory / "script.txt").write_text(_plain_script(pack), encoding="utf-8")
    append_log(
        settings,
        "social",
        f"youtube pack {directory.name} briefs={len(rows)} "
        f"chapters={len(content['chapters'])}",
    )
    build_ready_pack(settings, directory.name)
    return load_youtube_pack(settings, directory.name)


def _plain_script(pack: dict[str, Any]) -> str:
    lines = [str(pack.get("hook") or ""), ""]
    for chapter in pack.get("chapters") or []:
        lines += [str(chapter.get("title") or ""), ""]
        for point in chapter.get("talking_points") or []:
            lines.append(f"- {point}")
        lines.append("")
    lines += [str(pack.get("outro") or ""), ""]
    return "\n".join(lines)


def _pack_dir(settings: Settings, name: str) -> Path:
    return youtube_root(settings) / pack_slug(name)


def load_youtube_pack(settings: Settings, name: str) -> dict[str, Any]:
    directory = _pack_dir(settings, name)
    pack = read_json(directory / "pack.json")
    pack["pack_name"] = directory.name
    pack["directory"] = str(directory)
    pack["script_path"] = str(directory / "script.md")
    pack["ready_dir"] = str(directory / "ready")
    pack["ready_exists"] = (directory / "ready").is_dir()
    return pack


def build_ready_pack(settings: Settings, name: str) -> Path:
    """Write the ready-to-record folder for a weekly pack.

    Holds ``script.md``, ``titles.txt`` (one per line), ``description.txt``,
    ``tags.txt`` (comma-separated) and ``thumbnail.txt``. Nothing is uploaded;
    the operator records from the script and copies the metadata by hand.
    """
    pack = load_youtube_pack(settings, name)
    directory = Path(pack["directory"])
    ready = directory / "ready"
    if ready.exists():
        shutil.rmtree(ready)
    ready.mkdir(parents=True)
    (ready / "script.md").write_text(script_markdown(pack), encoding="utf-8")
    (ready / "titles.txt").write_text(
        "\n".join(pack.get("title_options") or []) + "\n", encoding="utf-8"
    )
    (ready / "description.txt").write_text(
        str(pack.get("description") or "").strip() + "\n", encoding="utf-8"
    )
    (ready / "tags.txt").write_text(
        ", ".join(pack.get("tags") or []) + "\n", encoding="utf-8"
    )
    thumbnail = str(pack.get("thumbnail_idea") or "").strip()
    (ready / "thumbnail.txt").write_text(
        (thumbnail + "\n") if thumbnail else "No thumbnail idea was generated.\n",
        encoding="utf-8",
    )
    append_log(settings, "social", f"youtube ready {pack['pack_name']} -> {ready}")
    return ready


def list_youtube_packs(settings: Settings) -> list[dict[str, Any]]:
    root = youtube_root(settings)
    if not root.exists():
        return []
    packs: list[dict[str, Any]] = []
    for path in root.glob("*/pack.json"):
        try:
            pack = read_json(path)
        except SocialError:
            continue
        pack["pack_name"] = path.parent.name
        pack["directory"] = str(path.parent)
        pack["ready_exists"] = (path.parent / "ready").is_dir()
        packs.append(pack)
    packs.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return packs


def delete_youtube_pack(settings: Settings, name: str) -> None:
    import shutil

    directory = _pack_dir(settings, name)
    if not directory.exists():
        raise YouTubeError("pack does not exist")
    shutil.rmtree(directory)
    append_log(settings, "social", f"youtube delete {directory.name}")
