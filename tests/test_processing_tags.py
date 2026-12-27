"""Deterministic domain tagging."""

from __future__ import annotations

from lexbrief.processing.tags import classify_domain, score_domains


def test_court_story_stays_in_law():
    assert (
        classify_domain(
            title="Supreme Court grants bail to former minister",
            content="The bench heard the petition and reserved judgment.",
            default="law",
        )
        == "law"
    )


def test_finance_story_from_a_technology_source_is_retagged():
    assert (
        classify_domain(
            title="RBI keeps repo rate unchanged as inflation eases",
            summary="The central bank left the policy rate unchanged.",
            default="technology",
        )
        == "finance"
    )


def test_model_story_is_tagged_ai_even_from_a_technology_source():
    assert (
        classify_domain(
            title="OpenAI releases a new large language model",
            content="The model was trained on a new dataset and benchmarked against Gemini.",
            default="technology",
        )
        == "ai"
    )


def test_unknown_text_falls_back_to_the_source_domain():
    assert classify_domain(title="A quiet afternoon", default="business") == "business"


def test_repetition_is_capped_so_one_keyword_cannot_dominate():
    scores = score_domains("bank " * 20)
    assert scores["finance"] == 2
