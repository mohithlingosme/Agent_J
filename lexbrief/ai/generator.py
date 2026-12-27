"""Event -> extraction -> signature brief, stored idempotently.

One event is processed at a time. A short article takes two calls (extraction and
brief); a long one takes up to three extraction calls plus the brief. Each stage
allows one JSON repair and the brief allows one length repair. Every call
re-checks free RAM through ``OllamaClient``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from lexbrief.ai.client import (
    InsufficientMemory,
    InvalidModelOutput,
    ModelResult,
    OllamaClient,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
)
from lexbrief.ai.prompts import (
    BRIEF_PROMPT_VERSION,
    BRIEF_SYSTEM,
    EXTRACTION_PROMPT_VERSION,
    EXTRACTION_SYSTEM,
    brief_prompt,
    extraction_prompt,
    length_repair_instruction,
)
from lexbrief.config import Settings
from lexbrief.processing.text import chunk_text, sample_text, shorten, word_count
from lexbrief.runlog import append_log
from lexbrief.storage.repo import Repository, utc_now

MAX_MATERIAL_CHARS = 3600
BRIEF_MIN_WORDS = 280
BRIEF_MAX_WORDS = 650
CHUNK_THRESHOLD_CHARS = 12000
CHUNK_SIZE_CHARS = 3800
CHUNK_OVERLAP_CHARS = 200
MAX_CHUNKS = 3

_LIST_KEYS = (
    "facts",
    "numbers",
    "dates",
    "parties",
    "legal_or_policy_points",
    "uncertainties",
)


def _text(value: object) -> str:
    return " ".join(str(value).split()).strip() if value is not None else ""


def _text_list(value: object, *, limit: int = 40) -> list[str]:
    if not isinstance(value, list):
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in value:
        if isinstance(item, dict):
            parts = [
                _text(item.get("value")),
                _text(item.get("unit")),
                _text(item.get("description")),
                _text(item.get("text")),
            ]
            if not any(parts):
                parts = [_text(value) for value in item.values()]
            text = " ".join(part for part in parts if part)
        else:
            text = _text(item)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _quotes(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, dict):
            text = _text(item.get("text"))
            speaker = _text(item.get("speaker"))
        else:
            text, speaker = _text(item), ""
        if text:
            result.append({"text": text, "speaker": speaker})
    return result[:20]


def _paragraphs(value: object) -> str:
    """Accept a paragraph string or a list of paragraph strings."""
    if isinstance(value, list):
        return "\n\n".join(text for text in (_text(item) for item in value) if text)
    return _text(value)


def normalize_context(payload: dict[str, Any]) -> dict[str, Any]:
    """Coerce the extraction object into the stable stored shape."""
    context = {
        "summary": _text(payload.get("summary")),
        "facts": _text_list(payload.get("facts")),
        "numbers": _text_list(payload.get("numbers")),
        "dates": _text_list(payload.get("dates")),
        "quotes": _quotes(payload.get("quotes")),
        "parties": _text_list(payload.get("parties")),
        "legal_or_policy_points": _text_list(payload.get("legal_or_policy_points")),
        "uncertainties": _text_list(payload.get("uncertainties")),
    }
    if not context["summary"] and not context["facts"]:
        raise ValueError("extraction returned neither a summary nor any facts")
    return context


def normalize_brief(payload: dict[str, Any]) -> dict[str, Any]:
    """Coerce the brief object and compose the stored body."""
    headline = _text(payload.get("headline"))
    lead = _paragraphs(payload.get("lead"))
    what_happened = _paragraphs(payload.get("what_happened"))
    why_it_matters = _paragraphs(payload.get("why_it_matters"))
    if not headline:
        raise ValueError("brief returned no headline")
    if not lead and not what_happened:
        raise ValueError("brief returned neither a lead nor what_happened")
    body = "\n\n".join(
        part for part in (lead, what_happened, why_it_matters) if part
    ).strip()
    return {
        "headline": headline,
        "lead": lead,
        "what_happened": what_happened,
        "why_it_matters": why_it_matters,
        "body": body,
        "word_count": word_count(body),
        "key_points": _text_list(payload.get("key_points"), limit=5),
        "caveats": _text_list(payload.get("caveats"), limit=5),
    }


def assemble_material(
    articles: list[dict[str, Any]], *, max_chars: int = MAX_MATERIAL_CHARS
) -> str:
    """Prompt material: metadata for every source plus a sampled primary body.

    Only the longest article contributes full text; the others contribute their
    summaries. Long judgments are sampled head/middle/tail instead of being cut
    arbitrarily, so the model sees the start, the holding and the conclusion.
    """
    if not articles:
        return ""
    primary = max(articles, key=lambda item: len(item.get("cleaned_text") or ""))
    others = [item for item in articles if item["article_id"] != primary["article_id"]]
    headers = "\n\n".join(
        f"[{article['article_id']}] {article['source']} | "
        f"{article.get('published_at') or 'date unknown'} | {article['title']}\n"
        f"URL: {article['url']}"
        for article in articles
    )
    # Reserve room for one short summary per secondary source before sampling the
    # primary body; otherwise a long judgment consumes the whole budget.
    reserve = min(1200, 500 * len(others))
    budget = max(1200, max_chars - len(headers) - reserve - 200)
    body = sample_text(primary.get("cleaned_text") or "", max_chars=budget)
    parts = [headers, f"PRIMARY ARTICLE {primary['article_id']}:\n{body}"]
    used = sum(len(part) for part in parts)

    extras: list[str] = []
    for article in others:
        room = max_chars - used - 80
        if room < 200:
            break
        summary = shorten(
            article.get("summary") or article.get("cleaned_text") or "",
            min(600, room),
        )
        line = (
            f"OTHER SOURCE {article['article_id']} ({article['source']}): {summary}"
        )
        extras.append(line)
        used += len(line)
    if extras:
        parts.append("\n".join(extras))
    return "\n\n".join(parts)


def _dedupe(items: list[str], *, limit: int = 40) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            result.append(item)
        if len(result) >= limit:
            break
    return result


def merge_contexts(contexts: list[dict[str, Any]]) -> dict[str, Any]:
    """Union the per-chunk extractions without duplicating repeated facts."""
    summary = next((context["summary"] for context in contexts if context["summary"]), "")
    merged: dict[str, Any] = {"summary": summary}
    for key in _LIST_KEYS:
        merged[key] = _dedupe(
            [item for context in contexts for item in context.get(key) or []]
        )
    quotes: list[dict[str, str]] = []
    seen_quotes: set[str] = set()
    for context in contexts:
        for quote in context.get("quotes") or []:
            key = quote["text"].casefold()
            if key not in seen_quotes:
                seen_quotes.add(key)
                quotes.append(quote)
    merged["quotes"] = quotes[:20]
    if not merged["summary"] and merged["facts"]:
        merged["summary"] = merged["facts"][0]
    return merged


def extraction_materials(articles: list[dict[str, Any]]) -> list[str]:
    """One material block, or head/middle/tail chunks for a very long judgment."""
    primary = max(articles, key=lambda item: len(item.get("cleaned_text") or ""))
    text = primary.get("cleaned_text") or ""
    if len(text) <= CHUNK_THRESHOLD_CHARS:
        return [assemble_material(articles)]

    chunks = chunk_text(
        text, size=CHUNK_SIZE_CHARS, overlap=CHUNK_OVERLAP_CHARS
    )
    if len(chunks) <= 1:
        return [assemble_material(articles)]
    if len(chunks) > MAX_CHUNKS:
        indexes = [0, len(chunks) // 2, len(chunks) - 1]
        chunks = [chunks[index] for index in indexes]

    headers = "\n\n".join(
        f"[{article['article_id']}] {article['source']} | "
        f"{article.get('published_at') or 'date unknown'} | {article['title']}\n"
        f"URL: {article['url']}"
        for article in articles
    )
    return [
        f"{headers}\n\nPRIMARY ARTICLE {primary['article_id']} "
        f"(chunk {index}/{len(chunks)}):\n{chunk}"
        for index, chunk in enumerate(chunks, start=1)
    ]


def _require_brief(result: ModelResult) -> dict[str, Any]:
    try:
        return normalize_brief(result.payload)
    except ValueError as exc:
        raise InvalidModelOutput(
            str(exc), raw=result.raw, thinking=result.thinking
        ) from exc


def _brief_id(event_id: str) -> str:
    digest = hashlib.sha1(event_id.encode("utf-8")).hexdigest()
    return f"brf_{digest[:12]}"


def _store_failure(
    repo: Repository,
    event: dict[str, Any],
    settings: Settings,
    exc: Exception,
    *,
    now: str,
) -> None:
    existing = repo.brief_for_event(str(event["event_id"]))
    created_at = (existing or {}).get("created_at") or now
    raw = getattr(exc, "raw", "") or ""
    repo.upsert_brief(
        {
            "brief_id": _brief_id(str(event["event_id"])),
            "event_id": str(event["event_id"]),
            "model": settings.model,
            "prompt_version": f"{EXTRACTION_PROMPT_VERSION}+{BRIEF_PROMPT_VERSION}",
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "raw_output": raw,
            "created_at": created_at,
            "updated_at": now,
        }
    )
    repo.mark_event(str(event["event_id"]), "failed", now=now)


def generate_event_brief(
    repo: Repository,
    settings: Settings,
    event: dict[str, Any],
    client: Any,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Generate and store one brief. A successful stored brief is never replaced."""
    now = now or utc_now()
    event_id = str(event["event_id"])
    existing = repo.successful_brief(event_id)
    if existing is not None:
        return {
            "status": "skipped",
            "event_id": event_id,
            "brief_id": existing["brief_id"],
            "word_count": existing["word_count"],
            "metrics": {},
        }

    articles = repo.event_articles(event_id)
    if not articles:
        raise ValueError(f"event {event_id} has no source articles")

    extractions: list[ModelResult] = []
    for material in extraction_materials(articles):
        extractions.append(
            client.generate_json(
                extraction_prompt(
                    domain=str(event["domain"]),
                    title=str(event["title"]),
                    event_date=event.get("event_date"),
                    material=material,
                ),
                system=EXTRACTION_SYSTEM,
                num_predict=settings.ollama_max_predict_extraction,
            )
        )
    contexts: list[dict[str, Any]] = []
    for result in extractions:
        try:
            contexts.append(normalize_context(result.payload))
        except ValueError as exc:
            raise InvalidModelOutput(
                str(exc), raw=result.raw, thinking=result.thinking
            ) from exc
    context = contexts[0] if len(contexts) == 1 else merge_contexts(contexts)

    if len(extractions) == 1:
        extraction_raw: Any = extractions[0].raw
        extraction_thinking: Any = len(extractions[0].thinking)
        extraction_metrics: Any = extractions[0].metrics
    else:
        extraction_raw = [result.raw for result in extractions]
        extraction_thinking = [len(result.thinking) for result in extractions]
        extraction_metrics = [result.metrics for result in extractions]

    article_ids = [article["article_id"] for article in articles]
    prompt = brief_prompt(context=context, article_ids=article_ids)
    brief_result: ModelResult = client.generate_json(
        prompt,
        system=BRIEF_SYSTEM,
        num_predict=settings.ollama_max_predict_brief,
    )
    brief = _require_brief(brief_result)
    if not BRIEF_MIN_WORDS <= brief["word_count"] <= BRIEF_MAX_WORDS:
        retry = client.generate_json(
            f"{prompt}\n\n{length_repair_instruction(brief['word_count'])}",
            system=BRIEF_SYSTEM,
            num_predict=settings.ollama_max_predict_brief,
            attempts=1,
        )
        brief = _require_brief(retry)
        brief_result = retry

    existing_row = repo.brief_for_event(event_id)
    created_at = (existing_row or {}).get("created_at") or now
    raw_output = json.dumps(
        {
            "extraction_raw": extraction_raw,
            "extraction_thinking_chars": extraction_thinking,
            "brief_raw": brief_result.raw,
            "brief_thinking_chars": len(brief_result.thinking),
        },
        ensure_ascii=False,
    )
    repo.upsert_brief(
        {
            "brief_id": _brief_id(event_id),
            "event_id": event_id,
            "model": settings.model,
            "prompt_version": f"{EXTRACTION_PROMPT_VERSION}+{BRIEF_PROMPT_VERSION}",
            "status": "ok",
            "headline": brief["headline"],
            "lead": brief["lead"],
            "body": brief["body"],
            "why_it_matters": brief["why_it_matters"],
            "key_points": brief["key_points"],
            "caveats": brief["caveats"],
            "word_count": brief["word_count"],
            "context": context,
            "raw_output": raw_output,
            "created_at": created_at,
            "updated_at": now,
        }
    )
    repo.mark_event(event_id, "done", now=now)
    append_log(
        settings,
        "ai",
        f"brief ok event={event_id} words={brief['word_count']} "
        f"extract_calls={len(extractions)} "
        f"brief_attempts={brief_result.attempts}",
    )
    return {
        "status": "ok",
        "event_id": event_id,
        "brief_id": _brief_id(event_id),
        "headline": brief["headline"],
        "word_count": brief["word_count"],
        "metrics": {
            "extraction": extraction_metrics,
            "extraction_calls": len(extractions),
            "extraction_attempts": sum(
                result.attempts for result in extractions
            ),
            "brief": brief_result.metrics,
            "brief_attempts": brief_result.attempts,
        },
    }


def _pending_selection(
    repo: Repository, *, limit: int, event_ids: list[str] | None
) -> list[dict[str, Any]]:
    if not event_ids:
        return repo.pending_events(limit)
    selected: list[dict[str, Any]] = []
    for event_id in event_ids:
        event = repo.get_event(event_id)
        if event is not None and int(event.get("article_count") or 0) > 0:
            selected.append(event)
    selected.sort(
        key=lambda event: event.get("event_date") or "", reverse=True
    )
    return selected[: max(1, int(limit))]


def generate_pending(
    settings: Settings,
    repo: Repository,
    *,
    limit: int = 1,
    event_ids: list[str] | None = None,
    dry_run: bool = False,
    client: Any | None = None,
) -> dict[str, Any]:
    """Generate briefs for pending events, newest first, with a hard limit."""
    pending = _pending_selection(repo, limit=limit, event_ids=event_ids)
    report: dict[str, Any] = {
        "command": "generate-briefs",
        "dry_run": dry_run,
        "model": settings.model,
        "prompt_versions": {
            "extraction": EXTRACTION_PROMPT_VERSION,
            "brief": BRIEF_PROMPT_VERSION,
        },
        "limit": limit,
        "requested": len(pending),
        "generated": 0,
        "skipped": 0,
        "failed": 0,
        "skipped_low_ram": 0,
        "aborted": "",
        "events": [],
    }
    if dry_run:
        report["events"] = [
            {
                "event_id": event["event_id"],
                "title": event["title"],
                "domain": event["domain"],
                "article_count": event["article_count"],
                "status": "planned",
            }
            for event in pending
        ]
        return report

    client = client or OllamaClient(settings)
    ensure = getattr(client, "ensure_ready", None)
    if callable(ensure):
        status = ensure()
        report["ollama"] = {
            "base_url": status.get("base_url"),
            "version": status.get("version"),
            "model": status.get("model"),
        }

    for event in pending:
        entry: dict[str, Any] = {
            "event_id": event["event_id"],
            "title": event["title"],
            "domain": event["domain"],
            "article_count": event["article_count"],
        }
        try:
            result = generate_event_brief(repo, settings, event, client)
        except InsufficientMemory as exc:
            entry.update(status="skipped_low_ram", error=str(exc))
            report["events"].append(entry)
            report["skipped_low_ram"] += 1
            report["aborted"] = str(exc)
            append_log(settings, "ai", f"skipped low RAM event={event['event_id']}: {exc}")
            break
        except (OllamaUnavailable, OllamaModelMissing) as exc:
            entry.update(status="failed", error=str(exc))
            report["events"].append(entry)
            report["failed"] += 1
            report["aborted"] = str(exc)
            append_log(settings, "ai", f"aborted event={event['event_id']}: {exc}")
            break
        except (OllamaError, ValueError, InvalidModelOutput) as exc:
            now = utc_now()
            _store_failure(repo, event, settings, exc, now=now)
            entry.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            report["events"].append(entry)
            report["failed"] += 1
            append_log(settings, "ai", f"failed event={event['event_id']}: {exc}")
            continue
        entry.update(result)
        report["events"].append(entry)
        if result["status"] == "ok":
            report["generated"] += 1
        else:
            report["skipped"] += 1
    return report
