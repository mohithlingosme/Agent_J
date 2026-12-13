"""The one definition of "the same words" that every evidence check uses.

Quote-level verification is only worth anything if the comparison underneath it is stable,
so folding lives here in one place rather than being re-derived at each call site. The
golden evaluator already folds text this way (``lexbrief/evaluation.py`` keeps its own
private copy so that nothing in the scoring path can be disturbed by an edit here), and
``tests/test_evidence_text.py`` pins the two together: if a change makes them disagree, the
suite fails rather than quietly producing a claim check that scores differently from the
evaluation it is supposed to support.

Everything in this module is pure and deterministic. Same input, same output, no model, no
network, no clock.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Sequence

_QUOTE_TRANSLATION = str.maketrans(
    {
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        " ": " ",
    }
)

#: Words that carry no evidentiary weight. Deliberately small: a validator should not treat
#: "shall", "may" or "court" as filler, because those are the words a legal claim is made of.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from",
    "had", "has", "have", "he", "her", "his", "in", "is", "it", "its", "of",
    "on", "or", "she", "that", "the", "their", "them", "they", "this", "to",
    "was", "were", "will", "with", "would", "said", "says", "also", "after",
    "before", "over", "under", "into", "about", "which", "who", "what", "when",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.][0-9]+)?")


def fold(text: object) -> str:
    """Casefold, strip accents and curly punctuation, and squeeze whitespace."""
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(value.casefold().translate(_QUOTE_TRANSLATION).split())


def tokens(text: object) -> list[str]:
    """The ordered token stream of ``text``, in the same folding :func:`fold` applies."""
    return _TOKEN_RE.findall(fold(text))


def significant(text: object) -> set[str]:
    """Meaningful tokens: length ≥ 3, not a stopword, naive singular for plurals."""
    result: set[str] = set()
    for token in tokens(text):
        if len(token) < 3 or token in STOPWORDS:
            continue
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        result.add(token)
    return result


def contains_sequence(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    """Whether ``needle`` appears in ``haystack`` as an uninterrupted run."""
    if not needle or len(needle) > len(haystack):
        return False
    width = len(needle)
    return any(
        list(haystack[index : index + width]) == list(needle)
        for index in range(len(haystack) - width + 1)
    )


def overlap(needle: object, haystack: object) -> float:
    """Share of ``needle``'s significant tokens found in ``haystack`` (0.0 – 1.0)."""
    wanted = significant(needle)
    if not wanted:
        return 0.0
    present = significant(haystack)
    return len({token for token in wanted if token in present}) / len(wanted)


def snippet(corpus_text: str, probe: str, *, radius: int = 90) -> str:
    """A window of the corpus around the first place ``probe`` occurs, for the report.

    Returns ``""`` when the probe is absent. The point is to let a human see *why* something
    was called grounded without opening the article, so this quotes the stored source rather
    than the brief: an excerpt of the claim's own text would prove nothing.
    """
    haystack = fold(corpus_text)
    needle = fold(probe)
    if not needle:
        return ""
    index = haystack.find(needle)
    if index < 0:
        # Fall back to the first distinctive token so the reader gets the neighbourhood.
        for token in tokens(probe):
            if len(token) >= 5 and token not in STOPWORDS:
                index = haystack.find(token)
                if index >= 0:
                    break
    if index < 0:
        return ""
    start = max(0, index - radius)
    end = min(len(corpus_text), index + len(needle) + radius)
    window = " ".join(str(corpus_text[start:end]).split())
    prefix = "…" if start else ""
    suffix = "…" if end < len(corpus_text) else ""
    return f"{prefix}{window}{suffix}"
