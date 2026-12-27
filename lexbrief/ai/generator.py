"""Event -> extraction -> signature brief, stored idempotently.

One event is processed at a time. A short article takes two calls (extraction and
brief); a long one takes up to three extraction calls plus the brief. Each stage
allows one JSON repair and the brief allows one length repair. Every call goes
through the model gateway, which re-checks free RAM and leaves an ``agent_runs``
row behind it.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from lexbrief.ai.client import (
    InsufficientMemory,
    InvalidModelOutput,
    ModelResult,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
)
from lexbrief.ai.gateway import GatewayDeferred, model_client
from lexbrief.ai.prompts import (
    BRIEF_PROMPT_VERSION,
    EXTRACTION_PROMPT_VERSION,
    EXTRACTION_SYSTEM,
    VOICE_DEFAULTS,
    brief_prompt,
    brief_system,
    extraction_prompt,
    length_repair_instruction,
)
from lexbrief.config import Settings
from lexbrief.content import profiles
from lexbrief.processing.text import chunk_text, sample_text, shorten, word_count
from lexbrief.runlog import append_log
from lexbrief.storage.repo import Repository, utc_now

MAX_MATERIAL_CHARS = 3600
#: The repair band when no voice profile is approved: the same 280-550 that has always been used, and
#: the numbers ``lexbrief.content.profiles`` derives from the prompt's 300-450 body budget. A brief
#: written under an approved profile is compared against that profile's band instead, so the trigger
#: for spending a second model call cannot disagree with the instruction the first call was given.
BRIEF_MIN_WORDS = 280
BRIEF_MAX_WORDS = 550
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


def _untrusted_text(text: Any) -> str:
    """Strip instruction-like sentences from external text before it reaches a model.

    Clean text comes back byte-identical (see :mod:`lexbrief.studio.untrusted`), so no
    existing prompt or evaluation fixture changes unless a source actually tries to
    inject instructions.
    """
    try:
        from lexbrief.studio.untrusted import sanitize_for_extraction

        return str(sanitize_for_extraction(str(text or ""))["text"])
    except Exception:  # noqa: BLE001 - hardening must never break generation
        return str(text or "")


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
        f"{article.get('published_at') or 'date unknown'} | {_untrusted_text(article['title'])}\n"
        f"URL: {article['url']}"
        for article in articles
    )
    # Reserve room for one short summary per secondary source before sampling the
    # primary body; otherwise a long judgment consumes the whole budget.
    reserve = min(1200, 500 * len(others))
    budget = max(1200, max_chars - len(headers) - reserve - 200)
    body = sample_text(_untrusted_text(primary.get("cleaned_text") or ""), max_chars=budget)
    parts = [headers, f"PRIMARY ARTICLE {primary['article_id']}:\n{body}"]
    used = sum(len(part) for part in parts)

    extras: list[str] = []
    for article in others:
        room = max_chars - used - 80
        if room < 200:
            break
        summary = shorten(
            _untrusted_text(article.get("summary") or article.get("cleaned_text") or ""),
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
    text = _untrusted_text(primary.get("cleaned_text") or "")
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


def _house_voice(
    repo: Repository, settings: Settings
) -> tuple[dict[str, Any], str, tuple[int, int], tuple[int, int]]:
    """The approved voice numbers, the ``prompt_version`` tag, the repair band and the body target.

    Read defensively, because a brief must still be written when the profile row is broken. A
    hand-edited ``voice_json`` is a real possibility on a machine whose owner has shell access, and the
    failure mode this avoids is the unacceptable one: the daily run stopping because of a style table.
    The fallback is the prompt's own numbers — the same ones this code used before profiles existed —
    and the refusal is logged so the owner hears about it instead of quietly writing to a stale style.

    The band and the body target come back together because they are two different questions. The band
    (``acceptable_words``) says whether a draft is worth a second model call; the target
    (``body_words``) is what that call is asked for. Only the first was ever passed, so an approved
    profile moved the trigger and left the instruction quoting the default numbers.
    """
    try:
        data = profiles.voice(repo.conn)
        return (
            dict(data["live"]),
            profiles.prompt_suffix(repo.conn),
            profiles.repair_band(repo.conn),
            tuple(data["fields"]["body_words"]),
        )
    except Exception as exc:  # noqa: BLE001 — a broken profile may not break a brief
        append_log(
            settings,
            "ai",
            f"voice profile ignored ({type(exc).__name__}: {exc}); writing to the prompt's own numbers",
        )
        return {}, "", (BRIEF_MIN_WORDS, BRIEF_MAX_WORDS), VOICE_DEFAULTS["body_words"]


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


def _off_band(words: int, band: tuple[int, int]) -> int:
    """How far ``words`` sits outside ``band``: 0 inside it, the gap to the nearer edge outside.

    The comparison a failed repair needs is not ``in band or not``. A draft has to be judged against
    the draft it replaced, and 173 words is further from a 280-550 band than 232 words is — which is
    exactly what the only production repair this install has produced did.
    """
    low, high = band
    if words < low:
        return low - words
    if words > high:
        return words - high
    return 0


def generate_event_brief(
    repo: Repository,
    settings: Settings,
    event: dict[str, Any],
    client: Any,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Generate and store one brief. A successful stored brief is never replaced.

    ``now`` is the caller's stamp and is honoured exactly, because the evaluation harness and the
    tests need a row that says what the clock said when they asked. Left unset — which is every
    production call, from :func:`generate_pending` — the row is stamped at the moment it is
    *written*, not the moment its event was picked up: measured on 2026-12-12, a brief whose content
    was finalised at 18:22:47Z carried ``created_at`` and ``updated_at`` of 18:01:09Z, which is when
    its extraction call started.
    """
    stamped_by_caller = now is not None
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
                stage="extraction",
                item_id=event_id,
                prompt_version=EXTRACTION_PROMPT_VERSION,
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
    live, suffix, band, target = _house_voice(repo, settings)
    prompt = brief_prompt(context=context, article_ids=article_ids, voice=live)
    system = brief_system(live)
    brief_result: ModelResult = client.generate_json(
        prompt,
        system=system,
        num_predict=settings.ollama_max_predict_brief,
        stage="brief",
        item_id=event_id,
        prompt_version=BRIEF_PROMPT_VERSION + suffix,
    )
    brief = _require_brief(brief_result)
    repair: dict[str, Any] = {}
    if not band[0] <= brief["word_count"] <= band[1]:
        # Same rule that governs ``_house_voice``: a style constraint may not destroy the news.
        # The brief in hand is the most expensive object on this machine — measured on the live
        # install, 682 s of extraction plus 493 s to write this brief on the only model there is.
        # Asking once for a shorter or longer version is right; letting that request fail — a
        # refused call, an unparsable reply, a timeout — throw away both the brief and every
        # minute that produced it is not. So the repair is attempted, and its failure is recorded
        # in ``raw_output`` and kept out of the outcome.
        out_of_band = brief["word_count"]
        repair = {"from_words": out_of_band, "band": [band[0], band[1]]}
        try:
            retry = client.generate_json(
                f"{prompt}\n\n{length_repair_instruction(out_of_band, target)}",
                system=system,
                num_predict=settings.ollama_max_predict_brief,
                attempts=1,
                stage="brief-length-repair",
                item_id=event_id,
                prompt_version=BRIEF_PROMPT_VERSION + suffix,
            )
            candidate = _require_brief(retry)
        except Exception as exc:  # noqa: BLE001 - the out-of-band brief survives its own repair
            repair["error"] = f"{type(exc).__name__}: {exc}"[:200]
            repair["kept_words"] = out_of_band
            repair["kept"] = "original"
            append_log(
                settings,
                "ai",
                f"brief length repair failed event={event_id}: {repair['error']} "
                f"— keeping the {out_of_band}-word brief outside the {band[0]}-{band[1]} band",
            )
        else:
            repair["to_words"] = candidate["word_count"]
            # A repair may come back parsable and still be a worse answer, and on this hardware it
            # has: the only repair the live install has produced took a 232-word draft to 173 words
            # against a 280-550 band, and the store kept it as ``status: ok`` after 357.094 s of the
            # only model. Nothing about that is a reason to spend a third call, but it is a reason to
            # keep whichever of the two drafts is nearer the band the first call was asked to hit.
            repaired_first = _off_band(candidate["word_count"], band) <= _off_band(out_of_band, band)
            repair["kept"] = "repaired" if repaired_first else "original"
            if repaired_first:
                brief = candidate
                brief_result = retry
            else:
                append_log(
                    settings,
                    "ai",
                    f"brief length repair backfired event={event_id}: {out_of_band} -> "
                    f"{candidate['word_count']} words against the {band[0]}-{band[1]} band "
                    "— keeping the draft that was nearer it",
                )

    existing_row = repo.brief_for_event(event_id)
    # ``written`` is the moment this row exists, not the moment its event was chosen. The failure path
    # in :func:`generate_pending` has always stamped itself with a fresh ``utc_now()``; the success path
    # used to carry its entry stamp through 21 minutes of model calls, so the brief that ``ai.log``
    # recorded at 18:22:47Z was stored as though it had been on disk since 18:01:09Z.
    written = now if stamped_by_caller else utc_now()
    created_at = (existing_row or {}).get("created_at") or written
    raw_output = json.dumps(
        {
            "extraction_raw": extraction_raw,
            "extraction_thinking_chars": extraction_thinking,
            "brief_raw": brief_result.raw,
            "brief_thinking_chars": len(brief_result.thinking),
            # Present only when a repair was attempted, so a row that never needed one is unchanged.
            **({"length_repair": repair} if repair else {}),
        },
        ensure_ascii=False,
    )
    brief_id = _brief_id(event_id)
    repo.upsert_brief(
        {
            "brief_id": brief_id,
            "event_id": event_id,
            "model": settings.model,
            # The suffix records which voice this brief was asked for, and is empty while no profile
            # is approved — so an approved style is visible in the row rather than only in a log.
            "prompt_version": f"{EXTRACTION_PROMPT_VERSION}+{BRIEF_PROMPT_VERSION}{suffix}",
            "status": "ok",
            "headline": brief["headline"],
            "lead": brief["lead"],
            "what_happened": brief["what_happened"],
            "body": brief["body"],
            "why_it_matters": brief["why_it_matters"],
            "key_points": brief["key_points"],
            "caveats": brief["caveats"],
            "word_count": brief["word_count"],
            "source_count": len(articles),
            "context": context,
            "raw_output": raw_output,
            "created_at": created_at,
            "updated_at": written,
        }
    )
    repo.mark_event(event_id, "done", now=written)
    # MB3-01 / B-01: a fresh brief must have claims before any verification report can
    # read the ledger. Best effort here — a ledger problem never discards a written brief;
    # the approval gate calls the same idempotent function as a hard pre-check.
    claim_report: dict[str, Any]
    try:
        from lexbrief.studio.claims_auto import ensure_brief_claims

        claim_report = ensure_brief_claims(repo.conn, brief_id)
    except Exception as exc:  # noqa: BLE001 - claim backfill must not lose a brief
        claim_report = {"brief_id": brief_id, "claims_created": 0, "note": f"failed: {exc}"}
        append_log(settings, "ai", f"claim backfill failed event={event_id}: {exc}")
    repair_note = ""
    if repair:
        if "error" in repair:
            repair_note = f" length_repair=failed, kept {repair['kept_words']} words"
        elif repair.get("kept") == "original":
            repair_note = (
                f" length_repair={repair['from_words']} -> {repair['to_words']} words,"
                f" kept {repair['from_words']} (nearer the band)"
            )
        else:
            repair_note = f" length_repair={repair['from_words']} -> {brief['word_count']} words"
    append_log(
        settings,
        "ai",
        f"brief ok event={event_id} words={brief['word_count']} "
        f"extract_calls={len(extractions)} "
        f"brief_attempts={brief_result.attempts}{repair_note}",
    )
    return {
        "status": "ok",
        "event_id": event_id,
        "brief_id": brief_id,
        "headline": brief["headline"],
        "word_count": brief["word_count"],
        "claims": claim_report,
        "metrics": {
            "extraction": extraction_metrics,
            "extraction_calls": len(extractions),
            "extraction_attempts": sum(
                result.attempts for result in extractions
            ),
            "brief": brief_result.metrics,
            "brief_attempts": brief_result.attempts,
            # Reported to the pass summary for the same reason it goes in ``raw_output``: a brief that
            # survived a failed repair is worth noticing, and without the key the only trace of it is a
            # word count outside the band and one line in ``ai.log``.
            **({"length_repair": repair} if repair else {}),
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
            # The voice tag belongs in the run report: a daily brief written under an approved profile
            # should say so on the same line as the prompt it came from.
            "brief": BRIEF_PROMPT_VERSION + profiles.prompt_suffix(repo.conn),
        },
        "limit": limit,
        "requested": len(pending),
        "generated": 0,
        "skipped": 0,
        "failed": 0,
        "deferred": 0,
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

    client = client or model_client(settings, agent="journalist", stage="brief")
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
        except GatewayDeferred as exc:
            # "Could not try" is a different fact from "the model answered badly", and it
            # has to stay a different fact in the database. This branch used to be the
            # generic one below, which wrote an ``error`` brief and marked the event
            # ``failed`` — and because ``pending_events`` selects ``status='pending'``, a
            # busy laptop retired the story permanently. Two events were burned on
            # 2026-12-12 while the model sat idle and Ollama answered normally.
            #
            # So: no brief, no event status change, stop the pass (the reason is machine-wide,
            # not per-event, so trying the next event would only repeat it), and say so.
            entry.update(status="deferred", error=str(exc))
            report["events"].append(entry)
            report["deferred"] += 1
            report["aborted"] = str(exc)
            append_log(settings, "ai", f"deferred event={event['event_id']}: {exc}")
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
