"""R3 / FR-020: RAG is retrieval grounding, not model training — wording guard."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

R3_MODULES = (
    "lexbrief/source_registry.py",
    "lexbrief/passages.py",
    "lexbrief/ingest.py",
    "lexbrief/retrieval.py",
    "lexbrief/retrieval_eval.py",
)

TRAINING_CLAIM = re.compile(
    r"fine[- ]?tun|retrain|train(?:s|ed|ing)?\s+(?:the\s+|a\s+|our\s+)?(?:foundation\s+|local\s+)?model",
    re.IGNORECASE,
)
NEGATION = re.compile(r"\b(?:not|never|no|without|does not|do not|cannot|can't|isn't|is not)\b", re.IGNORECASE)


def test_r3_modules_make_no_training_claim() -> None:
    for relative in R3_MODULES:
        text = (ROOT / relative).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if TRAINING_CLAIM.search(line):
                assert NEGATION.search(line), (
                    f"{relative}:{number} mentions training without a negation: {line.strip()}"
                )


def test_rag_spec_states_grounding_is_not_training() -> None:
    spec = (ROOT / "docs" / "knowledge" / "RAG_AND_RETRIEVAL_SPEC.md").read_text(
        encoding="utf-8"
    )
    lowered = spec.lower()
    assert "retrieval grounding, not training" in lowered
    assert "does not retrain or fine-tune" in lowered
    lines_with_training = [
        line for line in spec.splitlines() if TRAINING_CLAIM.search(line)
    ]
    assert lines_with_training
    for line in lines_with_training:
        assert NEGATION.search(line), f"training wording without negation: {line.strip()}"
