"""Deterministic brief scoring and golden-set loading, without a model server."""

from __future__ import annotations

import lexbrief.evaluation as evaluation
from lexbrief.config import Settings
from lexbrief.evaluation import (
    DEFAULT_GOLDEN_SET,
    GoldenCase,
    load_golden_set,
    normalize_number,
    numbers_in,
    run_evaluation,
    score_brief,
)

FILLER = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"


def _sentence(words: int, *, offset: int = 0) -> str:
    base = FILLER.split()
    rotated = base[offset % len(base) :] + base[: offset % len(base)]
    tokens = (rotated * ((words // len(base)) + 1))[:words]
    return " ".join(tokens) + "."


def _case(**overrides) -> GoldenCase:
    facts = (
        {
            "id": "liability",
            "text": "Shetty and Manghat were liable.",
            "keywords": ["shetty", "manghat"],
            "numbers": [],
        },
        {
            "id": "amount",
            "text": "The starting point was 5.397 billion.",
            "keywords": [],
            "numbers": ["5.397"],
        },
    )
    values = {
        "case_id": "case_one",
        "domain": "law",
        "event_title": "A case",
        "event_date": "2026-11-07T00:00:00+00:00",
        "article_paths": (),
        "expected_facts": facts,
        "style_notes": (),
        "forbidden_claims": ("criminal conviction",),
    }
    values.update(overrides)
    return GoldenCase(**values)


def _good_brief() -> dict:
    what = " ".join(f"detail{index}" for index in range(218)) + " 5.397 billion."
    return {
        "headline": "Court holds Shetty and Manghat liable for NMC fraud",
        "lead": _sentence(45),
        "what_happened": what,
        "why_it_matters": _sentence(90),
        "key_points": ["Shetty liable", "5.397 billion", "Final award pending"],
        "caveats": ["The final award is pending."],
        "word_count": 355,
    }


SOURCE = (
    "Shetty and Manghat were found liable. The starting point was $5.397 billion. "
    "The final award is pending."
)
CONTEXT = {"uncertainties": ["The final award is pending."]}


def _score(brief: dict, *, case: GoldenCase | None = None, source: str = SOURCE):
    return score_brief(
        brief,
        context=CONTEXT,
        source_text=source,
        case=case or _case(),
        thresholds=None,
    )


def test_number_normalization_handles_indian_and_western_commas():
    assert normalize_number("Rs 30,188 crore") == "30188"
    assert normalize_number("Rs 3,37,845") == "337845"
    assert normalize_number("19.60%") == "19.6"
    assert numbers_in("$5.397 billion and 80%") == {"5.397", "80"}


def test_a_well_formed_grounded_brief_passes():
    result = _score(_good_brief())
    assert result["verdict"] == "pass"
    assert result["score"] == 100
    assert result["sections"]["body"] == 356
    assert result["facts"]["coverage"] == 1.0
    assert result["flags"] == []


def test_two_undeclared_numbers_fail_grounding():
    brief = _good_brief()
    brief["what_happened"] += " 999 and 888."
    result = _score(brief)
    assert result["verdict"] == "fail"
    assert "unsupported_numbers" in {flag["code"] for flag in result["flags"]}
    assert set(result["grounding"]["unsupported_numbers"]) == {"999", "888"}


def test_an_unsupported_number_disclosed_in_caveats_only_warns():
    brief = _good_brief()
    brief["what_happened"] += " 999 was reported elsewhere."
    brief["caveats"].append("unverified: 999")
    result = _score(brief)
    assert result["verdict"] == "review"
    assert result["grounding"]["declared_unsupported_numbers"] == ["999"]
    assert result["grounding"]["unsupported_numbers"] == []


def test_an_invented_quote_fails():
    brief = _good_brief()
    brief["why_it_matters"] += ' “this quotation was never in the source material”'
    result = _score(brief)
    assert result["verdict"] == "fail"
    assert "unsupported_quotes" in {flag["code"] for flag in result["flags"]}


def test_forbidden_claims_and_clickbait_fail():
    brief = _good_brief()
    brief["headline"] = "Shocking: court holds Shetty liable"
    brief["why_it_matters"] += " The result is a criminal conviction."
    result = _score(brief)
    codes = {flag["code"] for flag in result["flags"]}
    assert result["verdict"] == "fail"
    assert {"clickbait_headline", "forbidden_claims"} <= codes


def test_missing_facts_and_short_lead_fail():
    case = _case(
        expected_facts=(
            {"id": "missing", "text": "x", "keywords": ["nevermentioned"], "numbers": []},
            {"id": "missing_two", "text": "x", "keywords": ["alsomissing"], "numbers": []},
            {"id": "liability", "text": "x", "keywords": ["shetty"], "numbers": []},
        )
    )
    brief = _good_brief()
    brief["lead"] = _sentence(12)
    result = _score(brief, case=case)
    codes = {flag["code"] for flag in result["flags"]}
    assert result["verdict"] == "fail"
    assert {"facts_missing", "lead_words_fail"} <= codes


def test_overlong_body_fails_the_acceptable_range():
    brief = _good_brief()
    brief["what_happened"] = _sentence(500)
    result = _score(brief)
    assert result["verdict"] == "fail"
    assert result["sections"]["body"] == 635


def test_golden_set_loads_ten_unique_cases_and_dry_run_lists_them():
    golden = load_golden_set(DEFAULT_GOLDEN_SET)
    assert len(golden.cases) == 10
    assert len({case.case_id for case in golden.cases}) == 10
    assert all(case.expected_facts for case in golden.cases)
    report = run_evaluation(
        Settings.from_env(), golden, limit=0, dry_run=True
    )
    assert report["cases_requested"] == 10
    assert all(case["status"] == "planned" for case in report["cases"])
    assert report["prompt_versions"]["brief"] == "brief-v3"


def test_accent_folding_matches_pena_in_source():
    case = _case(
        expected_facts=(
            {"id": "pena", "text": "x", "keywords": ["pena"], "numbers": []},
        )
    )
    brief = _good_brief()
    brief["headline"] = "Paraguay Senate impeaches President Santiago Pena"
    result = _score(brief, case=case, source="President Santiago Peña was impeached.")
    assert result["facts"]["coverage"] == 1.0


class _BrokenModelClient:
    """Accepts the request, then fails the way a malformed reply would."""

    def generate_json(self, *args, **kwargs):
        raise ValueError("model JSON did not parse")


def test_a_model_error_counts_as_a_failed_case():
    golden = load_golden_set(DEFAULT_GOLDEN_SET)
    report = run_evaluation(
        Settings.from_env(),
        golden,
        case_ids=[golden.cases[0].case_id],
        limit=1,
        client=_BrokenModelClient(),
    )
    assert report["cases"][0]["status"] == "failed"
    assert report["cases_run"] == 0
    assert report["cases_failed"] == 1
    assert report["status"] == "partial"


def test_a_case_without_scoring_does_not_crash_the_run(monkeypatch):
    def failed_case(*args, **kwargs):
        return {"case_id": "case_one", "status": "failed", "error": "no brief"}

    monkeypatch.setattr(evaluation, "run_case", failed_case)
    golden = load_golden_set(DEFAULT_GOLDEN_SET)
    report = run_evaluation(
        Settings.from_env(),
        golden,
        case_ids=[golden.cases[0].case_id],
        limit=1,
        client=object(),
    )
    assert report["cases_failed"] == 1
    assert report["cases_run"] == 0
    assert report["status"] == "partial"
