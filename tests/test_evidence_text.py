"""The shared text folding every evidence check rests on.

Two things are pinned here that the rest of the package depends on absolutely:

1. **Parity with the golden evaluator.** ``lexbrief/evaluation.py`` keeps a private copy of the
   same folding so that nothing in the scoring path can be disturbed by an edit here. That is
   only safe while the two agree, so this file says so out loud — if they drift, the suite fails
   instead of quietly producing a claim check that scores text differently from the evaluation
   built on the same words.
2. **Determinism.** Same input, same output, no clock, no locale, no model.
"""

from __future__ import annotations

import pytest

from lexbrief import evaluation
from lexbrief.evidence import text as T

#: Deliberately awkward input: curly punctuation, non-breaking space, accents, an en- and an
#: em-dash, Devanagari, a decimal, a plural, and capitalisation.
SAMPLES = (
    "",
    "   ",
    "Brent fell below $94 a barrel.",
    "BRENT  fell\u00a0below $94.50 a barrel",
    "“We urge Unity’s board to act” — the court said",
    "Supreme Court of India, New Delhi–Bengaluru bench",
    "दिल्ली high court ne kaha",
    "The petitioners' claims were dismissed; Regulations 4(3) apply.",
    "Café résumé naïve",
    "sections 302 and 306 of the IPC",
    "SEBI said the entity will refund 8.7% of investor dues",
)


# -- parity with the evaluator --------------------------------------------


def test_folding_matches_the_golden_evaluator() -> None:
    for sample in SAMPLES:
        assert T.fold(sample) == evaluation._fold(sample), sample


def test_significant_tokens_match_the_golden_evaluator() -> None:
    for sample in SAMPLES:
        assert T.significant(sample) == evaluation._significant(sample), sample


def test_stopword_lists_are_identical() -> None:
    assert T.STOPWORDS == evaluation._STOPWORDS


def test_token_regexes_are_identical() -> None:
    for sample in SAMPLES:
        assert T.tokens(sample) == evaluation._tokens(sample), sample


# -- folding ---------------------------------------------------------------


def test_fold_is_idempotent_and_reaches_the_same_form_from_either_quote_style() -> None:
    curly = "“It’s a – fine, café day”"
    once = T.fold(curly)
    assert T.fold(once) == once
    assert once == T.fold('"It\'s a - fine, cafe day"')


def test_fold_removes_no_break_space_and_collapses_runs() -> None:
    assert T.fold("a\u00a0\u00a0\u00a0b") == "a b"
    assert T.fold(None) == ""
    assert T.fold(3.5) == "3.5"


def test_tokens_keep_decimals_and_split_on_punctuation() -> None:
    assert T.tokens("8.7% of dues, ref: R-12") == ["8.7", "of", "dues", "ref", "r", "12"]


def test_significant_drops_fillers_short_words_and_keeps_legal_vocabulary() -> None:
    words = T.significant("the court shall impose penalties")
    assert {"court", "shall", "impose", "penaltie"} <= words, "plural folds to naive singular"
    assert "the" not in words
    assert not any(len(word) < 3 for word in words)


# -- comparison ------------------------------------------------------------


def test_contains_sequence_requires_an_uninterrupted_run() -> None:
    hay = T.tokens("the Supreme Court of India heard the appeal")
    assert T.contains_sequence(hay, T.tokens("Supreme Court of India"))
    assert not T.contains_sequence(hay, T.tokens("Supreme India Court"))
    assert not T.contains_sequence(hay, [])
    assert not T.contains_sequence(["a"], ["a", "b"])


def test_overlap_is_a_share_of_the_needle_not_of_the_haystack() -> None:
    needle = "SEBI ordered the refund of investor dues"
    assert T.overlap(needle, needle) == 1.0
    # Every significant word of the needle is present, so order alone does not reduce the score;
    # a long haystack can only ever raise it.
    assert T.overlap(needle, needle + " " + "irrelevant filler words about weather in monsoon") == 1.0
    assert T.overlap("SEBI ordered the refund", "nothing alike here at all") < 0.4
    assert T.overlap("", "anything") == 0.0
    assert T.overlap("the of and", "the of and") == 0.0, "no significant words, no score"


def test_overlap_bounds() -> None:
    share = T.overlap("abcdefgh ijklmn op", "abcdefgh ijklmn")
    assert 0.0 <= share <= 1.0
    assert share == pytest.approx(1.0), "both tokens of the needle are present"


# -- snippets --------------------------------------------------------------


def test_snippet_quotes_the_corpus_not_the_claim() -> None:
    corpus = (
        "NEW DELHI: The regulator on Tuesday ordered the company to refund investor dues "
        "within three months and warned that failure would attract penal interest at eight "
        "per cent per annum on every outstanding amount owed to affected applicants under the "
        "consultation framework notified earlier this year."
    )
    window = T.snippet(corpus, "penal interest")
    assert "penal interest" in T.fold(window)
    assert window.startswith("…") and window.endswith("…"), "an excerpt is visibly an excerpt"
    assert len(window) < len(corpus) + 2
    # A match near the very start has nothing before it to elide, so only the tail gets a marker.
    head = T.snippet(corpus, "refund investor dues")
    assert "refund investor dues" in T.fold(head)
    assert not head.startswith("…") and head.endswith("…")


def test_snippet_returns_empty_when_there_is_nothing_to_show() -> None:
    assert T.snippet("nothing here", "quantum computing") == ""
    assert T.snippet("nothing here", "") == ""


def test_snippet_falls_back_to_a_distinctive_token() -> None:
    corpus = "the tribunal dismissed the petition as withdrawn after hearing both sides"
    # The exact probe is absent, but "tribunal" is distinctive enough to locate the neighbourhood.
    assert "tribunal" in T.snippet(corpus, "Tribunal dismissed")


def test_radius_controls_the_window() -> None:
    corpus = "x" * 400 + " needle here " + "y" * 400
    narrow = T.snippet(corpus, "needle here", radius=10)
    wide = T.snippet(corpus, "needle here", radius=60)
    assert len(narrow) < len(wide)
