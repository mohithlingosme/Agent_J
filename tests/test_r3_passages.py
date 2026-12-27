"""R3: passage extraction with exact character offsets (FR-011, FR-012)."""

from __future__ import annotations

import hashlib

from lexbrief import passages


def test_normalize_keeps_offsets_aligned_and_sha_matches_stdlib() -> None:
    raw = "line one\r\nline two\rline three"
    assert passages.normalize_text(raw) == "line one\nline two\nline three"
    assert passages.text_sha256("hello") == hashlib.sha256(b"hello").hexdigest()
    assert passages.count_tokens("one two  three\nfour") == 4
    assert passages.count_tokens("   ") == 0
    assert passages.extract_passages("") == []
    assert passages.extract_passages("  \n\n  ") == []


def test_paragraph_offsets_index_into_the_normalized_text_exactly() -> None:
    raw = "First paragraph here.\r\n\r\nSecond paragraph here.\r\n\r\nThird paragraph here."
    normalized = passages.normalize_text(raw)
    extracted = passages.extract_passages(raw)
    assert [item["ordinal"] for item in extracted] == list(range(len(extracted)))
    assert len(extracted) == 3
    for item in extracted:
        assert normalized[item["char_start"] : item["char_end"]] == item["text"]
        assert item["char_count"] == len(item["text"])
        assert item["text_sha256"] == hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
        assert item["token_count"] == len(item["text"].split())
        assert item["kind"] == "paragraph"
        assert item["page_no"] == 1
        assert passages.verify_passage(raw, item) is True


def test_headings_become_sections_and_later_paragraphs_inherit_their_reference() -> None:
    raw = (
        "THE SAMPLE ACT, 2026\n\n"
        "Preamble text here.\n\n"
        "12. Definitions\n\n"
        "In this Act, Board means the Board.\n\n"
        "Article 21\n\n"
        "Right to life text."
    )
    extracted = passages.extract_passages(raw)
    kinds = [(item["kind"], item["section_ref"]) for item in extracted]
    assert kinds[0] == ("section", "THE SAMPLE ACT, 2026")
    assert kinds[1] == ("paragraph", "THE SAMPLE ACT, 2026")
    assert kinds[2] == ("section", "12. Definitions")
    assert kinds[3] == ("paragraph", "12. Definitions")
    assert kinds[4] == ("section", "Article 21")
    assert kinds[5] == ("paragraph", "Article 21")
    # A prose sentence starting with "Section 4." is body text, not a heading.
    prose = passages.extract_passages(
        "Section 4. No person shall be deprived of property except by authority of law."
    )
    assert len(prose) == 1
    assert prose[0]["kind"] == "paragraph"
    for item in extracted:
        assert passages.verify_passage(raw, item) is True


def test_form_feed_splits_pages_and_page_numbers_are_one_based() -> None:
    raw = "Page one text.\x0cPage two text.\x0cPage three text."
    extracted = passages.extract_passages(raw)
    assert [item["page_no"] for item in extracted] == [1, 2, 3]
    assert extracted[1]["text"] == "Page two text."
    for item in extracted:
        assert passages.verify_passage(raw, item) is True


def test_long_block_is_split_on_boundaries_within_the_size_bound() -> None:
    sentences = " ".join(f"Sentence number {n} carries some words." for n in range(1, 60))
    extracted = passages.extract_passages(sentences, max_chars=200)
    assert len(extracted) > 2
    assert all(item["char_count"] <= 200 for item in extracted)
    assert all(item["kind"] == "paragraph" for item in extracted)
    for item in extracted:
        assert passages.verify_passage(sentences, item) is True
    # Every non-space character of the source is covered exactly once.
    rebuilt = "".join(item["text"] for item in extracted)
    assert "".join(rebuilt.split()) == "".join(sentences.split())


def test_verify_passage_rejects_tampered_offsets_text_and_hash() -> None:
    raw = "First paragraph.\n\nSecond paragraph."
    extracted = passages.extract_passages(raw)
    item = dict(extracted[1])
    assert passages.verify_passage(raw, item) is True

    bad_offsets = dict(item, char_start=item["char_start"] + 1)
    assert passages.verify_passage(raw, bad_offsets) is False

    bad_text = dict(item, text=item["text"] + "!")
    assert passages.verify_passage(raw, bad_text) is False

    bad_hash = dict(item, text_sha256="0" * 64)
    assert passages.verify_passage(raw, bad_hash) is False

    out_of_range = dict(item, char_end=len(raw) + 50)
    assert passages.verify_passage(raw, out_of_range) is False
