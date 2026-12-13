"""Versioned prompts for the two DeepSeek-R1 stages.

Prompt text is data, not logic: bump ``EXTRACTION_PROMPT_VERSION`` or
``BRIEF_PROMPT_VERSION`` whenever the wording or JSON contract changes, and the
database records which version produced each brief.

DeepSeek-R1 emits inline reasoning for verbose prompts. With ``think: false``
and Ollama's JSON grammar that reasoning cannot be parsed, so the model falls
back to ``{}``. These prompts stay short and explicit: they fit the answer and
the 2048-token context without a chain-of-thought preamble.

The budget numbers are data, not prose: they live in :data:`VOICE_DEFAULTS` and reach the text
through :func:`voice_numbers`, so an approved voice profile (:mod:`lexbrief.content.profiles`) can
move the lead or body range without anyone editing a prompt. With no profile approved the rendered
strings are byte-identical to the ones this file has always sent — a profile is an override, never a
rewrite. Changing the *wording* or the JSON contract is still a version bump, not a profile change.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

EXTRACTION_PROMPT_VERSION = "extract-v3"
BRIEF_PROMPT_VERSION = "brief-v3"

EXTRACTION_SYSTEM = (
    "You are LexBrief's fact extractor. Use only the supplied article. Copy "
    "names, figures, dates and quotes exactly. Never infer or add outside "
    "knowledge. Return one JSON object, no reasoning."
)

BRIEF_SYSTEM = (
    "You are LexBrief, a neutral brief writer for law, business, finance, "
    "technology and AI news. Use only the supplied EVENT. Every number, date, "
    "name and quote must appear in EVENT. No outside knowledge, no first person, "
    "no clickbait or judgment. Attribute contested claims to their source. If a "
    "major claim is not supported by EVENT, omit it or mark it 'unverified' in "
    "caveats. The body (lead + what_happened + why_it_matters) must total 300-450 "
    "words. Do not repeat the lead in what_happened. Return one JSON object, no "
    "reasoning."
)

REPAIR_INSTRUCTION = (
    "Your previous answer was not a valid JSON object. Return only a valid JSON object "
    "that matches the required shape. Do not add markdown, prose or comments."
)

_LENGTH_INSTRUCTION = (
    "Your previous draft was {words} words. Rewrite the brief so that lead, "
    "what_happened and why_it_matters total between {low} and {high} words. Keep every "
    "fact, number and quote grounded in EVENT and return the same JSON shape."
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
        'Return JSON with: "summary" (2-4 factual sentences, attributing claims), '
        '"facts" (max 8 self-contained statements with names and dates), '
        '"numbers" (max 8 exact strings with value and unit, e.g. "Rs 2.23 trillion", '
        'copied verbatim), "dates" (max 6 exact strings), "quotes" (max 5 of '
        '{"text","speaker"}, verbatim only), "parties" (max 8 full names), '
        '"legal_or_policy_points" (max 5: instrument, court or agency, holding), '
        '"uncertainties" (max 5: disputes, unnamed sources, conflicting figures). '
        "Use [] when a field has no support. Do not infer."
    )


def brief_prompt(
    *,
    context: dict[str, Any],
    article_ids: Iterable[str],
    voice: Mapping[str, Any] | None = None,
) -> str:
    """The brief instruction, with every budget read from :func:`voice_numbers`.

    ``voice`` is the approved profile's field mapping, or ``None``. With ``None`` — or with a profile
    that changes no budget this prompt prints — the text is the same string brief-v3 has always sent,
    so nothing about a machine with no approved profile changes.
    """
    numbers = voice_numbers(voice)
    ids = ", ".join(str(article_id) for article_id in article_ids)
    return (
        "EVENT:\n"
        f"{json.dumps(context, ensure_ascii=False, indent=2)}\n\n"
        f"SOURCE ARTICLE IDS: {ids}\n\n"
        "Write one signature brief. The lead, what_happened and why_it_matters must "
        f"total {numbers['body_words']} words. Budgets:\n"
        f'- "headline": {numbers["headline_words"]} words, specific actor and action; no question,'
        " clickbait or pun;\n"
        f'- "lead": {numbers["lead_sentences"]} sentences, {numbers["lead_words"]} words, the single'
        " most important development "
        "(who, what, when, where, why now); no background or caveats;\n"
        f'- "what_happened": {numbers["what_happened_paragraphs"]} paragraphs,'
        f' {numbers["what_happened_words"]} words total, 2-4 sentences each; '
        "chronology, named parties, exact numbers and attributed quotes from EVENT; "
        "do not repeat the lead;\n"
        f'- "why_it_matters": 1 paragraph, {numbers["why_it_matters_words"]} words, the concrete'
        " consequence for law, "
        "business, finance, technology or AI; no speculation beyond EVENT;\n"
        f'- "key_points": {numbers["key_points"]} one-line takeaways; include the most important'
        " number when "
        "EVENT has one;\n"
        f'- "caveats": {numbers["caveats"]} short strings for disputed, single-source or unconfirmed'
        ' points; '
        'prefix any claim not supported by EVENT with "unverified: ";\n'
        '- "source_article_ids": the supplied ids actually used.\n'
        "Quote only words copied verbatim from EVENT. Return one JSON object with "
        "exactly these keys."
    )


def length_repair_instruction(
    words: int, body_words: Iterable[int] | None = None
) -> str:
    """The one extra instruction a draft outside the band is sent back with.

    ``body_words`` is the live voice's target, and its default is
    :data:`VOICE_DEFAULTS`, so a machine with no approved profile asks for the same sentence this
    module shipped with. That is not decoration: the trigger that calls this reads
    ``profiles.repair_band``, which is derived from ``body_words``, and a repair text that kept its
    own literal is precisely the drift :mod:`lexbrief.content.profiles` documents as the reason the
    band is derived rather than set — *"a profile whose prompt says 300-450 and whose repair trigger
    says something else."*
    """
    low, high = tuple(body_words) if body_words else VOICE_DEFAULTS["body_words"]
    return _LENGTH_INSTRUCTION.format(words=words, low=int(low), high=int(high))


#: Every number :func:`brief_prompt` prints, in one place. These are the same fields an approved
#: :mod:`lexbrief.content.profiles` voice row can override, field by field.
#:
#: A prompt rendered from these defaults is byte-identical to the prompt this module shipped with,
#: which is the whole point of passing the voice in rather than editing the text: brief-v3 stays
#: brief-v3 on a machine with no approved profile, and a profile changes the numbers it owns and
#: nothing else. A test compares the rendered default against a captured copy of the old literal.
VOICE_DEFAULTS: dict[str, tuple[int, int]] = {
    "body_words": (300, 450),
    "headline_words": (4, 16),
    "lead_sentences": (1, 2),
    "lead_words": (35, 60),
    "what_happened_paragraphs": (3, 5),
    "what_happened_words": (180, 280),
    "why_it_matters_words": (70, 120),
    "key_points": (3, 5),
    "caveats": (1, 4),
}

#: ``acceptable_words`` reaches the prompt as ``body_words`` plus a pad, and the prompt never prints
#: the repair band, so a voice mapping arriving from the profile store carries one key too many.
_IGNORED_IN_PROMPT = frozenset({"acceptable_words"})


def _range(pair: Iterable[int]) -> str:
    """``[300, 450]`` as ``300-450``, and ``[2, 2]`` as ``2`` — a one-number budget reads as itself."""
    values = [int(value) for value in pair]
    if len(values) == 1:
        values = [values[0], values[0]]
    if len(values) != 2 or values[0] > values[1] or values[0] <= 0:
        raise ValueError(f"a prompt budget is one or two positive whole numbers, got {pair!r}")
    return str(values[0]) if values[0] == values[1] else f"{values[0]}-{values[1]}"


def voice_numbers(voice: Mapping[str, Any] | None = None) -> dict[str, str]:
    """The budget strings the prompt will print, from the voice where it states one.

    Unknown keys raise: a profile field that the prompt does not render is a drift bug, and silently
    ignoring it is how a house style gets approved and then quietly not applied.
    """
    merged: dict[str, tuple[int, int]] = {key: tuple(value) for key, value in VOICE_DEFAULTS.items()}
    for field, value in (voice or {}).items():
        name = str(field)
        if name in _IGNORED_IN_PROMPT:
            continue
        if name not in merged:
            raise ValueError(
                f"the brief prompt has no {name!r} budget to change; it renders"
                f" {', '.join(sorted(VOICE_DEFAULTS))}"
            )
        items = [int(v) for v in (value if isinstance(value, (list, tuple)) else [value])]
        merged[name] = (items[0], items[-1])
    return {name: _range(pair) for name, pair in merged.items()}


def brief_system(voice: Mapping[str, Any] | None = None) -> str:
    """The system line, with the body budget replaced by the profile's if one is approved.

    Deliberately a substitution into :data:`BRIEF_SYSTEM` rather than a rebuilt string: the one
    number in that sentence is the only thing a voice profile is allowed to say there, and the rest
    of the line is the writing contract that a prompt version bump owns.
    """
    numbers = voice_numbers(voice)
    if numbers["body_words"] == _range(VOICE_DEFAULTS["body_words"]):
        return BRIEF_SYSTEM
    return BRIEF_SYSTEM.replace(
        f"{_range(VOICE_DEFAULTS['body_words'])} words", f"{numbers['body_words']} words"
    )
