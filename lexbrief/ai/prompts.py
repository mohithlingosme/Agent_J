"""Versioned prompts for the two DeepSeek-R1 stages.

Prompt text is data, not logic: bump ``EXTRACTION_PROMPT_VERSION`` or
``BRIEF_PROMPT_VERSION`` whenever the wording or JSON contract changes, and the
database records which version produced each brief.
"""

from __future__ import annotations

import json
from typing import Any, Iterable

EXTRACTION_PROMPT_VERSION = "extract-v2"
BRIEF_PROMPT_VERSION = "brief-v2"

# DeepSeek-R1 emits inline reasoning for verbose prompts. With ``think: false``
# and Ollama's JSON grammar that reasoning cannot be parsed, so the model falls
# back to ``{}``. These prompts stay short and explicit: they fit the answer and
# the 2048-token context without a chain-of-thought preamble.
EXTRACTION_SYSTEM = (
    "You are LexBrief's fact extractor. Use only the supplied article. "
    "Never add outside knowledge. Return one JSON object, no reasoning."
)

BRIEF_SYSTEM = (
    "You are LexBrief, a neutral brief writer for law, business, finance, "
    "technology and AI news. Use only the supplied extraction. Never invent a "
    "fact, number, date, quote or party. Attribute contested claims. The body "
    "(lead + what_happened + why_it_matters) must total 300-450 words. Do not "
    "repeat the lead in what_happened. Return one JSON object, no reasoning."
)

REPAIR_INSTRUCTION = (
    "Your previous answer was not a valid JSON object. Return only a valid JSON object "
    "that matches the required shape. Do not add markdown, prose or comments."
)

_LENGTH_INSTRUCTION = (
    "Your previous draft was {words} words. Rewrite the brief so that lead, "
    "what_happened and why_it_matters total between 300 and 450 words. Keep the same "
    "facts and return the same JSON shape."
)


def extraction_prompt(
    *,
    domain: str,
    title: str,
    event_date: str | None,
    material: str,
) -> str:
    return (
        f"TITLE: {title}\n"
        f"DATE: {event_date or 'unknown'}\n"
        f"DOMAIN: {domain}\n"
        f"ARTICLE:\n{material}\n\n"
        'Return JSON with: "summary" (2-4 factual sentences), '
        '"facts" (max 8 short strings), "numbers" (max 8 strings such as '
        '"25.65% net profit growth", not objects), "dates" (max 6 strings), '
        '"quotes" (max 5 of {"text","speaker"}), "parties" (max 8 strings), '
        '"legal_or_policy_points" (max 5 strings), "uncertainties" (max 5 strings). '
        "Use [] when a field has no support. Copy figures, dates and quotes exactly."
    )


def brief_prompt(
    *,
    context: dict[str, Any],
    article_ids: Iterable[str],
) -> str:
    ids = ", ".join(str(article_id) for article_id in article_ids)
    return (
        "EVENT:\n"
        f"{json.dumps(context, ensure_ascii=False, indent=2)}\n\n"
        f"SOURCE ARTICLE IDS: {ids}\n\n"
        "Write a signature brief of 300-450 words in total. Return JSON with:\n"
        '"headline": short, specific, no clickbait;\n'
        '"lead": 1-2 sentences (35-60 words) with the single most important development;\n'
        '"what_happened": 3-5 paragraphs totalling 180-280 words, 2-4 sentences each, '
        "adding facts and context without repeating the lead;\n"
        '"why_it_matters": one paragraph of 70-120 words on the consequence;\n'
        '"key_points": 3-5 one-line takeaways;\n'
        '"caveats": what is unconfirmed or limited by the sourcing;\n'
        '"source_article_ids": ids used.'
    )


def length_repair_instruction(words: int) -> str:
    return _LENGTH_INSTRUCTION.format(words=words)
