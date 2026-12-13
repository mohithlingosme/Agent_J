"""Text normalisation, boilerplate removal, hashing and light chunking.

Everything here is deterministic and offline. The goal is not linguistic quality:
it is a stable, comparable corpus so exact duplicates collapse, titles cluster
reliably and a long judgment can be sampled into a prompt without loading the
whole document into the model window.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INLINE_SPACE = re.compile(r"[ \t\f\v]+")
_BLANK_RUN = re.compile(r"\n{3,}")
_WORD = re.compile(r"\b[\w'’-]+\b")
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")

# Whole lines that a publisher's template repeats around the article body.
_BOILERPLATE = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"^(advertisement|sponsored(\s+content)?)\b",
        r"^(subscribe|sign up|register)(\s+to|\s+for|\s+now|\s+here)?\b",
        r"^follow us(\s+on)?\b",
        r"^(share|share this|share on)\b",
        r"^(read more|read also|also read|related(\s+stories|\s+articles)?)\b",
        r"^(recommended|you may also like)\b",
        r"^(download|get)\s+the\s+app\b",
        r"^listen to this article\b",
        r"^(photo|image|picture)(\s+credit|\s+source)?\s*:",
        r"^(credit|source)\s*:",
        r"^(disclaimer|copyright|©)\b",
        r"^all rights reserved\b",
        r"^(terms of use|privacy policy)\b",
        r"^click here\b",
        r"^(watch|video)\s*:",
        r"^(tags?|topics?)\s*:",
    )
)

_STOPWORDS = frozenset(
    """
    a about after again against all also am an and any are as at be because been
    before being between both but by can could did do does doing down during each
    few for from further had has have having he her here hers herself him himself
    his how i if in into is it its itself just may me might more most my myself
    new no nor not now of off on once only or other our ours ourselves out over
    own same she should so some such than that the their theirs them themselves
    then there these they this those through to too under until up very via was
    we were what when where which while who whom why will with would you your
    yours yourself yourselves says said say told tells
    """.split()
)


def normalize_text(raw: object) -> str:
    """Unicode-normalise, unescape entities and collapse template whitespace."""
    if not isinstance(raw, str):
        return ""
    text = html.unescape(raw)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = _CONTROL.sub("", text)
    lines = [_INLINE_SPACE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    return _BLANK_RUN.sub("\n\n", text).strip()


def _is_boilerplate(line: str) -> bool:
    if not line or len(line) > 300:
        return False
    return any(pattern.match(line) for pattern in _BOILERPLATE)


def strip_boilerplate(text: str) -> str:
    kept = [line for line in text.split("\n") if not _is_boilerplate(line)]
    return _BLANK_RUN.sub("\n\n", "\n".join(kept)).strip()


def clean_text(raw: object) -> str:
    """The canonical stored form: normalised, template lines removed."""
    return strip_boilerplate(normalize_text(raw))


def content_hash(text: str) -> str:
    """Stable exact-duplicate key. Case and whitespace differences collapse."""
    canonical = normalize_text(text).casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def word_count(text: str) -> int:
    return len(_WORD.findall(text or ""))


def shorten(text: str, max_chars: int) -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    cut = text.rfind(" ", 0, max_chars)
    if cut < max_chars // 2:
        cut = max_chars
    return text[:cut].rstrip() + "…"


def chunk_text(text: str, *, size: int = 4000, overlap: int = 200) -> list[str]:
    """Split on word boundaries only when a document exceeds ``size`` characters."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind(" ", start + int(size * 0.8), end)
            if boundary > start:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def sample_text(text: str, *, max_chars: int = 5200) -> str:
    """Head + middle + tail excerpt for long documents (judgments, transcripts).

    Sampling keeps a prompt inside the 2048-token context without pretending the
    whole document was read; the extraction prompt sees explicit gap markers.
    """
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    head_size = int(max_chars * 0.6)
    middle_size = int(max_chars * 0.2)
    tail_size = max_chars - head_size - middle_size
    middle_start = max(head_size, len(text) // 2 - middle_size // 2)
    middle = text[middle_start : middle_start + middle_size]
    return (
        f"{text[:head_size].rstrip()}\n\n[...]\n\n"
        f"{middle.strip()}\n\n[...]\n\n"
        f"{text[-tail_size:].lstrip()}"
    )


def title_tokens(title: object) -> set[str]:
    """Significant lower-case tokens for title similarity and event keywords."""
    if not isinstance(title, str):
        return set()
    tokens: set[str] = set()
    for raw in _TOKEN.findall(unicodedata.normalize("NFKC", title).lower()):
        if raw in _STOPWORDS or raw.isdigit() or len(raw) < 3:
            continue
        if "'" not in raw and len(raw) > 4 and raw.endswith("s") and not raw.endswith("ss"):
            raw = raw[:-1]
        tokens.add(raw)
    return tokens
