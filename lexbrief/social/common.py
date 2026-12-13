"""Shared helpers for the social agents: one model job at a time, pack paths."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from lexbrief.config import Settings
from lexbrief.locks import acquire, release


class SocialError(RuntimeError):
    """A social pack could not be generated or read."""


@contextmanager
def model_lock(settings: Settings, *, label: str = "another model job") -> Iterator[Path]:
    """Hold the same cross-process lock as brief generation.

    ``reclaim_stale`` is safe here: a crashed panel must not block the schedule
    forever, and a live process is still refused.
    """
    path = (settings.logs_root / "ai" / "generate.lock").resolve()
    acquire(path, reclaim_stale=True, label=label)
    try:
        yield path
    finally:
        release(path)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def clean_text(value: object, limit: int = 0) -> str:
    text = " ".join(str(value or "").split()).strip()
    if limit and len(text) > limit:
        return text[: max(0, limit - 1)].rstrip() + "…"
    return text


def text_list(value: object, *, limit: int = 12, item_limit: int = 200) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = clean_text(item, item_limit)
        if text and text not in result:
            result.append(text)
        if len(result) >= limit:
            break
    return result


def pack_slug(value: str) -> str:
    """A filename-safe token; ids are already safe, but never trust a form."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    if not slug or slug in {".", ".."}:
        raise SocialError("invalid pack identifier")
    return slug


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SocialError(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(payload, dict):
        raise SocialError(f"{path.name} is not a JSON object")
    return payload


def metric_summary(result: Any) -> dict[str, Any]:
    metrics = getattr(result, "metrics", {}) or {}
    keep = (
        "total_duration",
        "eval_count",
        "prompt_eval_count",
        "available_mb",
        "ram_floor_mb",
    )
    summary = {key: metrics[key] for key in keep if key in metrics}
    if getattr(result, "attempts", 1) > 1:
        summary["attempts"] = result.attempts
    return summary


def instagram_root(settings: Settings) -> Path:
    return (Path(settings.social_root) / "instagram").resolve()


def youtube_root(settings: Settings) -> Path:
    return (Path(settings.social_root) / "youtube").resolve()
