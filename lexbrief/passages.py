"""Passage extraction with exact, verifiable character offsets (R3, spec §6.2–§6.4).

Every passage is a slice of the normalised document text: ``text[char_start:char_end]``
equals the passage text byte-for-byte, and ``text_sha256`` is the SHA-256 of that UTF-8
slice. That is what lets a claim cite "the exact words, at this position" and lets
:func:`verify_passage` re-check the quote later without trusting the extractor.

Extraction is deliberately mechanical (stdlib only, no model):

* normalise line endings (``\\r\\n`` / ``\\r`` → ``\\n``) before offsets are taken;
* split on form-feed (``\\f``) page breaks, incrementing ``page_no`` from 1;
* blank-line separated blocks become paragraphs unless the block is a single short line
  that looks like a section heading (``Article 21 ...``, ``Section 12 ...``, ``Rule 4 ...``,
  ``CHAPTER III``, ``PART II``, ``Schedule 2``, ``12A. ...``); the heading is its own
  ``kind='section'`` passage and following passages inherit its ``section_ref``;
* a block longer than ``max_chars`` is split on sentence boundaries (or hard-wrapped as a
  last resort) so retrieval units stay bounded while every slice still maps back exactly.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

__all__ = [
    "DEFAULT_MAX_CHARS",
    "count_tokens",
    "extract_passages",
    "normalize_text",
    "text_sha256",
    "verify_passage",
]

DEFAULT_MAX_CHARS = 1200

#: A heading line: enumerator (+ short title), or an all-caps structural label.
_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:Article|ARTICLE|Section|SECTION|Sec\.|Rule|RULE|Regulation|REGULATION|Clause|CLAUSE|"
    r"Chapter|CHAPTER|Part|PART|Schedule|SCHEDULE|Annexure|ANNEXURE|Order|ORDER)"
    r"\s+[0-9IVXLC][0-9A-Za-z.\-()]*(?:\s+[^\n]{1,120})?"
    r"|[0-9]{1,3}[A-Z]?[.)]\s+[A-Z][^\n]{1,140}"
    r"|[A-Z][A-Z0-9 ,&()\-]{2,80}"
    r")$"
)

#: An enumerator-only line such as "Section 4." / "CHAPTER III" may end with a period.
_ENUMERATOR_ONLY_RE = re.compile(
    r"^(?:Article|ARTICLE|Section|SECTION|Sec\.|Rule|RULE|Regulation|REGULATION|Clause|"
    r"CLAUSE|Chapter|CHAPTER|Part|PART|Schedule|SCHEDULE|Annexure|ANNEXURE|Order|ORDER)"
    r"\s+[0-9IVXLC][0-9A-Za-z.\-()]*\.?$"
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;:])\s+")


def normalize_text(raw: Any) -> str:
    """Normalise line endings only; every other character (and its offset) is preserved."""
    text = "" if raw is None else str(raw)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_sha256(text: str) -> str:
    """SHA-256 of ``text`` encoded as UTF-8."""
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def count_tokens(text: str) -> int:
    """A cheap, deterministic token estimate: whitespace-separated words."""
    return len(str(text or "").split())


def _is_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 160:
        return False
    if not _HEADING_RE.match(stripped):
        return False
    if stripped.endswith(".") and not _ENUMERATOR_ONLY_RE.match(stripped):
        # A line ending in a full stop is prose unless it is just an enumerator.
        return False
    return len(stripped.split()) <= 14


def _page_segments(text: str) -> list[tuple[int, int, int]]:
    """(page_no, start, end) for each form-feed separated segment."""
    segments: list[tuple[int, int, int]] = []
    page = 1
    start = 0
    while True:
        index = text.find("\f", start)
        if index < 0:
            segments.append((page, start, len(text)))
            break
        segments.append((page, start, index))
        page += 1
        start = index + 1
    return segments


def _blocks(text: str, start: int, end: int) -> list[tuple[int, int, str]]:
    """Blank-line separated blocks inside ``text[start:end]`` with absolute offsets."""
    blocks: list[tuple[int, int, str]] = []
    pos = start
    block_start: int | None = None
    block_end = start
    segment = text[start:end]
    for line in segment.split("\n"):
        line_end = pos + len(line)
        if line.strip():
            if block_start is None:
                block_start = pos
            block_end = line_end
        else:
            if block_start is not None:
                blocks.append((block_start, block_end, text[block_start:block_end]))
                block_start = None
        pos = line_end + 1  # account for the newline separator
    if block_start is not None:
        blocks.append((block_start, block_end, text[block_start:block_end]))
    return blocks


def _split_long(text: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    """Split ``text[start:end]`` into slices of at most ``max_chars`` on sentence edges."""
    pieces: list[tuple[int, int]] = []
    cursor = start
    while end - cursor > max_chars:
        window = text[cursor : cursor + max_chars + 1]
        cut = -1
        for match in _SENTENCE_SPLIT_RE.finditer(window):
            if match.start() <= 0:
                continue
            cut = match.start()
        if cut <= 0:
            newline = text.rfind("\n", cursor, cursor + max_chars + 1)
            cut = newline - cursor if newline > cursor else max_chars
        piece_end = cursor + cut
        # Trim trailing whitespace from the slice while keeping offsets exact.
        while piece_end > cursor and text[piece_end - 1].isspace():
            piece_end -= 1
        if piece_end <= cursor:
            piece_end = min(end, cursor + max_chars)
        pieces.append((cursor, piece_end))
        cursor = piece_end
        while cursor < end and text[cursor].isspace():
            cursor += 1
    if cursor < end:
        trimmed_end = end
        while trimmed_end > cursor and text[trimmed_end - 1].isspace():
            trimmed_end -= 1
        if trimmed_end > cursor:
            pieces.append((cursor, trimmed_end))
    return pieces


def extract_passages(
    raw_text: Any,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[dict[str, Any]]:
    """Extract ordered passages with exact offsets into the normalised text.

    Returns a list of dicts (``ordinal`` starts at 0). Offsets are relative to
    :func:`normalize_text` of the input — :func:`verify_passage` checks the invariant
    ``normalized[start:end] == passage['text']``.
    """
    text = normalize_text(raw_text)
    limit = max(80, int(max_chars or DEFAULT_MAX_CHARS))
    passages: list[dict[str, Any]] = []
    section_ref = ""
    paragraph_no = 0

    def emit(
        start: int,
        end: int,
        *,
        kind: str,
        page_no: int,
        ref: str,
    ) -> None:
        nonlocal paragraph_no
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end <= start:
            return
        body = text[start:end]
        if kind == "paragraph":
            paragraph_no += 1
        passages.append(
            {
                "ordinal": len(passages),
                "kind": kind,
                "section_ref": ref,
                "page_no": page_no,
                "paragraph_no": paragraph_no if kind == "paragraph" else 0,
                "char_start": start,
                "char_end": end,
                "char_count": end - start,
                "text": body,
                "text_sha256": text_sha256(body),
                "token_count": count_tokens(body),
            }
        )

    for page_no, seg_start, seg_end in _page_segments(text):
        for block_start, block_end, body in _blocks(text, seg_start, seg_end):
            stripped = body.strip()
            if not stripped:
                continue
            if _is_heading(stripped) and "\n" not in stripped:
                section_ref = stripped[:160]
                emit(block_start, block_end, kind="section", page_no=page_no, ref=section_ref)
                continue
            if len(body) <= limit:
                emit(block_start, block_end, kind="paragraph", page_no=page_no, ref=section_ref)
                continue
            for piece_start, piece_end in _split_long(text, block_start, block_end, limit):
                emit(
                    piece_start,
                    piece_end,
                    kind="paragraph",
                    page_no=page_no,
                    ref=section_ref,
                )
    return passages


def verify_passage(source_text: Any, passage: dict[str, Any]) -> bool:
    """Whether ``passage`` is an exact slice of ``source_text`` with a matching hash.

    ``source_text`` may be the raw document text; it is normalised first.
    """
    text = normalize_text(source_text)
    try:
        start = int(passage.get("char_start", -1))
        end = int(passage.get("char_end", -1))
    except (TypeError, ValueError):
        return False
    if start < 0 or end < start or end > len(text):
        return False
    body = text[start:end]
    if body != str(passage.get("text", "")):
        return False
    expected = str(passage.get("text_sha256", ""))
    return not expected or expected == text_sha256(body)
