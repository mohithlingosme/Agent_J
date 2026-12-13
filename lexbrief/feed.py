"""RSS 2.0 output for exported LexBrief briefs, standard library only."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any, Iterable

from xml.sax.saxutils import escape


def _rfc822(value: object) -> str:
    try:
        moment = datetime.fromisoformat(str(value or ""))
    except ValueError:
        moment = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return format_datetime(moment)


def _publishers(item: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for source in item.get("sources") or []:
        name = str(source.get("source") or "")
        if name and name not in names:
            names.append(name)
    return names


def _description(item: dict[str, Any]) -> str:
    body = " ".join(str(item.get("description") or "").split())
    count = int(item.get("source_count") or 0)
    if count > 1:
        publishers = _publishers(item)
        suffix = f"Multiple sources: {count} articles"
        if publishers:
            suffix += " from " + ", ".join(publishers)
        body = f"{body} {suffix}.".strip()
    return body


def render_feed(
    items: Iterable[dict[str, Any]],
    *,
    base_url: str,
    generated_at: str = "",
    title: str = "LexBrief",
    description: str = "Grounded briefs from LexBrief.",
) -> str:
    """Render an RSS 2.0 document for the given export items."""
    base = (base_url or "http://127.0.0.1:8765").rstrip("/")
    built = _rfc822(generated_at)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<rss version="2.0">',
        "<channel>",
        f"<title>{escape(title)}</title>",
        f"<link>{escape(base)}/</link>",
        f"<description>{escape(description)}</description>",
        f"<lastBuildDate>{built}</lastBuildDate>",
        "<generator>LexBrief</generator>",
    ]
    for item in items:
        count = int(item.get("source_count") or 0)
        lines += [
            "<item>",
            f"<title>{escape(str(item.get('title') or 'Untitled brief'))}</title>",
            f"<link>{escape(str(item.get('link') or base))}</link>",
            f"<guid isPermaLink=\"false\">{escape(str(item.get('guid') or ''))}</guid>",
            f"<pubDate>{_rfc822(item.get('pub_date'))}</pubDate>",
            f"<category>{escape(str(item.get('domain') or ''))}</category>",
        ]
        if count > 1:
            lines.append("<category>multi-source</category>")
        lines += [
            f"<description>{escape(_description(item))}</description>",
            "</item>",
        ]
    lines += ["</channel>", "</rss>", ""]
    return "\n".join(lines)


__all__ = ["render_feed"]
