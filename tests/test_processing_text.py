"""Normalisation, boilerplate, hashing and light chunking."""

from __future__ import annotations

from lexbrief.processing.text import (
    chunk_text,
    clean_text,
    content_hash,
    normalize_text,
    sample_text,
    shorten,
    title_tokens,
    word_count,
)


def test_normalize_unescapes_entities_and_collapses_template_whitespace():
    raw = "  Dr&#39;s   clinic\r\n\r\n\r\nLine\u00a0two\x00  "
    assert normalize_text(raw) == "Dr's clinic\n\nLine two"


def test_clean_text_drops_repeated_template_lines_but_keeps_prose():
    raw = (
        "The court granted bail on Friday.\n"
        "Also read: Another story about the same case\n"
        "Subscribe to our newsletter\n"
        "The bench noted that the investigation is continuing and set the next hearing for December."
    )
    cleaned = clean_text(raw)
    assert cleaned.startswith("The court granted bail")
    assert "Also read" not in cleaned
    assert "Subscribe" not in cleaned
    assert "next hearing for December" in cleaned


def test_long_lines_that_merely_start_with_a_template_word_are_kept():
    line = "Also read this detailed analysis of the judgment and its consequences " + "x" * 300
    assert line in clean_text(line)


def test_content_hash_ignores_case_and_whitespace_but_not_words():
    assert content_hash("Hello   World") == content_hash(" hello world ")
    assert content_hash("hello world") != content_hash("hello there")


def test_word_count_counts_words_not_punctuation():
    assert word_count("One, two; three's four.") == 4


def test_shorten_cuts_on_a_word_boundary():
    shortened = shorten("alpha beta gamma delta", 12)
    assert shortened == "alpha beta…"
    assert shorten("short", 20) == "short"


def test_chunk_text_returns_one_piece_below_the_limit():
    assert chunk_text("small body", size=4000) == ["small body"]


def test_chunk_text_splits_long_documents_without_losing_ends():
    text = " ".join(f"word{i}" for i in range(2000))
    chunks = chunk_text(text, size=4000, overlap=100)
    assert len(chunks) > 1
    assert all(len(chunk) <= 4000 for chunk in chunks)
    assert chunks[0].startswith("word0")
    assert chunks[-1].endswith("word1999")


def test_sample_text_keeps_head_middle_and_tail_with_gap_markers():
    text = "A" * 3000 + "B" * 3000 + "C" * 3000
    sampled = sample_text(text, max_chars=1000)
    assert sampled.startswith("A")
    assert "B" in sampled
    assert sampled.endswith("C")
    assert sampled.count("[...]") == 2
    assert len(sampled) <= 1030


def test_title_tokens_drop_stopwords_and_normalise_plurals():
    tokens = title_tokens("The Supreme Court directs the police on bail pleas")
    assert "supreme" in tokens
    assert "court" in tokens
    assert "plea" in tokens
    assert "the" not in tokens
