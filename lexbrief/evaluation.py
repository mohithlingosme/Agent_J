"""Golden-set evaluation for LexBrief briefs.

The evaluator never writes to the production database. Each case is loaded into
an in-memory SQLite database, the normal ``generate_event_brief`` path writes the
brief there, and deterministic rules score it against the frozen article and the
case's expected facts. Reports are JSON plus a reviewable Markdown rendering.

Scoring is intentionally heuristic, not a second model: length and structure,
expected-fact coverage, unsupported numbers and quotes, forbidden claims,
caveat coverage, and tone.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from lexbrief.ai.client import (
    InsufficientMemory,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
)
from lexbrief.ai.gateway import model_client
from lexbrief.ai.generator import generate_event_brief
from lexbrief.ai.prompts import BRIEF_PROMPT_VERSION, EXTRACTION_PROMPT_VERSION
from lexbrief.config import PROJECT_ROOT, Settings
from lexbrief.processing.text import content_hash, word_count
from lexbrief.storage.repo import Repository, connect, utc_now

DEFAULT_GOLDEN_SET = PROJECT_ROOT / "evaluation" / "golden_set.json"

DEFAULT_THRESHOLDS: dict[str, Any] = {
    "body_words": [300, 450],
    "acceptable_words": [280, 550],
    "lead_words": [35, 60],
    "what_happened_words": [180, 280],
    "why_it_matters_words": [70, 120],
    "headline_words": [4, 16],
    "key_points": [3, 5],
    "fact_coverage_pass": 0.8,
    "fact_coverage_review": 0.6,
}

_CLICKBAIT = (
    "shocking",
    "unbelievable",
    "you won't believe",
    "game-changer",
    "game changer",
    "must-see",
    "jaw-dropping",
    "bombshell",
    "explosive",
    "insane",
    "slams",
    "blasts",
    "destroys",
    "read this",
)
_OPINION = (
    "devastating",
    "disastrous",
    "catastrophic",
    "outrageous",
    "reckless",
    "brilliant",
    "triumph",
    "shameful",
)
_SPECULATION = ("only time will tell", "it remains to be seen", "no one knows")
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from",
    "had", "has", "have", "he", "her", "his", "in", "is", "it", "its", "of",
    "on", "or", "she", "that", "the", "their", "them", "they", "this", "to",
    "was", "were", "will", "with", "would", "said", "says", "also", "after",
    "before", "over", "under", "into", "about", "which", "who", "what", "when",
}
_NUMBER_RE = re.compile(r"(?<![\w.])([0-9][0-9,]*(?:\.[0-9]+)?)")
_QUOTE_RE = re.compile(r"[“\"]([^”\"]{12,300})[”\"]")
_SENTENCE_RE = re.compile(r"[.!?](?=\s|$)")
_FIRST_PERSON_RE = re.compile(r"\b(I|we|our|us|my|me)\b")
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_TRANSLATION = str.maketrans(
    {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
     "\u2013": "-", "\u2014": "-"}
)


class EvaluationError(RuntimeError):
    """The golden set or a case cannot be used."""


# -- text helpers ---------------------------------------------------------


def _fold(text: object) -> str:
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(value.casefold().translate(_TRANSLATION).split())


def _tokens(text: object) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:[.][0-9]+)?", _fold(text))


def _significant(text: object) -> set[str]:
    result: set[str] = set()
    for token in _tokens(text):
        if len(token) < 3 or token in _STOPWORDS:
            continue
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        result.add(token)
    return result


def _contains_sequence(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    width = len(needle)
    return any(
        list(haystack[index : index + width]) == list(needle)
        for index in range(len(haystack) - width + 1)
    )


def keyword_present(keyword: object, text: object) -> bool:
    needle = _tokens(keyword)
    if not needle:
        return False
    return _contains_sequence(_tokens(text), needle)


def normalize_number(value: object) -> str:
    match = re.search(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    if match is None:
        return ""
    number = match.group(0).replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    else:
        number = number.lstrip("0") or "0"
    return number


def numbers_in(text: object) -> set[str]:
    return {
        normalize_number(match.group(1))
        for match in _NUMBER_RE.finditer(_fold(text))
    } - {""}


def quoted_spans(text: object) -> list[str]:
    return [match.group(1).strip() for match in _QUOTE_RE.finditer(str(text or ""))]


def _merge_thresholds(overrides: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(DEFAULT_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if key in merged and isinstance(value, list) and len(value) == 2:
            merged[key] = [int(value[0]), int(value[1])]
        elif key in merged:
            merged[key] = value
    return merged


# -- golden set ------------------------------------------------------------


@dataclass(frozen=True)
class GoldenCase:
    case_id: str
    domain: str
    event_title: str
    event_date: str | None
    article_paths: tuple[Path, ...]
    expected_facts: tuple[dict[str, Any], ...]
    style_notes: tuple[str, ...]
    forbidden_claims: tuple[str, ...]


@dataclass(frozen=True)
class GoldenSet:
    path: Path
    version: int
    thresholds: dict[str, Any]
    cases: tuple[GoldenCase, ...]


def load_golden_set(path: Path | str = DEFAULT_GOLDEN_SET) -> GoldenSet:
    target = Path(path)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise EvaluationError(f"cannot read golden set {target}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise EvaluationError(f"invalid JSON in {target}: {exc}") from exc
    if not isinstance(payload, dict):
        raise EvaluationError("golden set must be a JSON object")
    if int(payload.get("version") or 0) != 1:
        raise EvaluationError("unsupported golden set version (expected 1)")
    raw_cases = payload.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise EvaluationError("golden set contains no cases")

    cases: list[GoldenCase] = []
    seen: set[str] = set()
    for raw in raw_cases:
        if not isinstance(raw, dict):
            raise EvaluationError("each case must be an object")
        case_id = str(raw.get("case_id") or "").strip()
        if not re.fullmatch(r"[a-z0-9_]+", case_id):
            raise EvaluationError(f"invalid case_id: {case_id!r}")
        if case_id in seen:
            raise EvaluationError(f"duplicate case_id: {case_id}")
        seen.add(case_id)
        articles = raw.get("articles")
        if not isinstance(articles, list) or not articles:
            raise EvaluationError(f"case {case_id} has no articles")
        article_paths = tuple((target.parent / str(item)).resolve() for item in articles)
        for article_path in article_paths:
            if not article_path.is_file():
                raise EvaluationError(f"case {case_id} article missing: {article_path}")
        facts = raw.get("expected_facts")
        if not isinstance(facts, list) or not facts:
            raise EvaluationError(f"case {case_id} has no expected_facts")
        if not all(isinstance(fact, dict) and fact.get("id") for fact in facts):
            raise EvaluationError(f"case {case_id} has an invalid expected fact")
        cases.append(
            GoldenCase(
                case_id=case_id,
                domain=str(raw.get("domain") or ""),
                event_title=str(raw.get("event_title") or ""),
                event_date=str(raw.get("event_date") or "") or None,
                article_paths=article_paths,
                expected_facts=tuple(facts),
                style_notes=tuple(str(note) for note in raw.get("style_notes") or []),
                forbidden_claims=tuple(
                    str(claim) for claim in raw.get("forbidden_claims") or []
                ),
            )
        )
    return GoldenSet(
        path=target,
        version=int(payload.get("version") or 1),
        thresholds=_merge_thresholds(payload.get("thresholds")),
        cases=tuple(cases),
    )


def load_article(path: Path) -> dict[str, Any]:
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvaluationError(f"cannot read article {path}: {exc}") from exc
    required = ("article_id", "source", "domain", "url", "title", "cleaned_text")
    missing = [key for key in required if not snapshot.get(key)]
    if missing:
        raise EvaluationError(f"article {path} is missing {', '.join(missing)}")
    return snapshot


def _article_record(snapshot: dict[str, Any], now: str) -> dict[str, Any]:
    text = str(snapshot["cleaned_text"])
    return {
        "article_id": str(snapshot["article_id"]),
        "source": str(snapshot["source"]),
        "domain": str(snapshot["domain"]),
        "url": str(snapshot["url"]),
        "canonical_url": str(snapshot.get("canonical_url") or snapshot["url"]),
        "title": str(snapshot["title"]),
        "author": str(snapshot.get("author") or ""),
        "published_at": snapshot.get("published_at") or None,
        "summary": str(snapshot.get("summary") or ""),
        "cleaned_text": text,
        "content_hash": content_hash(text),
        "content_chars": len(text),
        "fetched_at": str(snapshot.get("published_at") or now),
        "ingested_at": now,
        "raw_json": "{}",
    }


def build_case_repo(
    case: GoldenCase, snapshots: Sequence[dict[str, Any]], *, now: str
) -> tuple[Any, Repository, dict[str, Any]]:
    """Load one case into an isolated in-memory database."""
    connection = connect(":memory:")
    repo = Repository(connection)
    records = [_article_record(snapshot, now) for snapshot in snapshots]
    for record in records:
        repo.insert_article(record)
    digest = hashlib.sha1(case.case_id.encode("utf-8")).hexdigest()[:10]
    event_id = f"evt_eval_{digest}"
    repo.create_event(
        event_id=event_id,
        domain=case.domain,
        title=case.event_title,
        event_date=case.event_date,
        now=now,
    )
    for record in records:
        repo.attach_article(
            event_id=event_id, article=record, similarity=1.0, now=now
        )
    event = repo.get_event(event_id)
    if event is None:
        raise EvaluationError(f"could not build event for {case.case_id}")
    return connection, repo, event


# -- scoring ---------------------------------------------------------------


def _range_status(
    count: int, target: Sequence[int], *, warn_pad: int
) -> str:
    low, high = int(target[0]), int(target[1])
    if low <= count <= high:
        return "ok"
    if low - warn_pad <= count <= high + warn_pad:
        return "warn"
    return "fail"


def _sentence_count(text: str) -> int:
    return max(1, len(_SENTENCE_RE.findall(text.strip())))


def fact_present(fact: dict[str, Any], text: str) -> bool:
    keywords = [str(item) for item in fact.get("keywords") or []]
    numbers = [normalize_number(item) for item in fact.get("numbers") or []]
    if any(not keyword_present(keyword, text) for keyword in keywords):
        return False
    if any(number not in numbers_in(text) for number in numbers):
        return False
    if keywords or numbers:
        return True
    expected = _significant(fact.get("text"))
    if not expected:
        return False
    present = _significant(text)
    return len(expected & present) / len(expected) >= 0.6


def _quote_supported(quote: str, source: str) -> bool:
    normalized_quote = _fold(quote).strip(" .,;:!?'\"")
    if not normalized_quote:
        return True
    if normalized_quote in _fold(source):
        return True
    return _contains_sequence(_tokens(source), _tokens(normalized_quote))


def _derive_what_happened(body: str, lead: str, why: str) -> str:
    rest = (body or "").strip()
    if lead and rest.startswith(lead):
        rest = rest[len(lead) :].strip()
    if why and rest.endswith(why):
        rest = rest[: -len(why)].rstrip()
    return rest


def brief_from_row(row: dict[str, Any]) -> dict[str, Any]:
    lead = str(row.get("lead") or "")
    why = str(row.get("why_it_matters") or "")
    body = str(row.get("body") or "")
    what_happened = str(row.get("what_happened") or "") or _derive_what_happened(
        body, lead, why
    )
    try:
        key_points = json.loads(row.get("key_points_json") or "[]")
    except json.JSONDecodeError:
        key_points = []
    try:
        caveats = json.loads(row.get("caveats_json") or "[]")
    except json.JSONDecodeError:
        caveats = []
    return {
        "headline": str(row.get("headline") or ""),
        "lead": lead,
        "what_happened": what_happened,
        "why_it_matters": why,
        "body": body,
        "key_points": [str(item) for item in key_points if item],
        "caveats": [str(item) for item in caveats if item],
        "word_count": int(row.get("word_count") or 0),
        "source_article_ids": [],
    }


def score_brief(
    brief: dict[str, Any],
    *,
    context: dict[str, Any],
    source_text: str,
    case: GoldenCase | dict[str, Any],
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    limits = _merge_thresholds(thresholds)
    expected_facts = (
        list(case.expected_facts)
        if isinstance(case, GoldenCase)
        else list(case.get("expected_facts") or [])
    )
    forbidden = (
        list(case.forbidden_claims)
        if isinstance(case, GoldenCase)
        else list(case.get("forbidden_claims") or [])
    )

    headline = str(brief.get("headline") or "")
    lead = str(brief.get("lead") or "")
    what_happened = str(brief.get("what_happened") or "")
    why = str(brief.get("why_it_matters") or "")
    key_points = [str(item) for item in brief.get("key_points") or []]
    caveats = [str(item) for item in brief.get("caveats") or []]
    body = "\n\n".join(part for part in (lead, what_happened, why) if part)
    prose = "\n\n".join(part for part in (headline, body, "\n".join(key_points)) if part)
    full_text = "\n\n".join(part for part in (prose, "\n".join(caveats)) if part)

    flags: list[dict[str, Any]] = []

    def flag(code: str, severity: str, message: str, **detail: Any) -> None:
        entry: dict[str, Any] = {
            "code": code,
            "severity": severity,
            "message": message,
        }
        if detail:
            entry["detail"] = detail
        flags.append(entry)

    words = {
        "headline": word_count(headline),
        "lead": word_count(lead),
        "what_happened": word_count(what_happened),
        "why_it_matters": word_count(why),
        "body": word_count(body),
        "lead_sentences": _sentence_count(lead) if lead else 0,
    }

    # Structure
    for field_name, label in (
        ("headline", "headline"),
        ("lead", "lead"),
        ("what_happened", "what_happened"),
        ("why_it_matters", "why_it_matters"),
    ):
        if not str(brief.get(field_name) or "").strip():
            flag(
                f"missing_{field_name}",
                "fail",
                f"The brief has no {label}.",
            )
    if len(key_points) < limits["key_points"][0]:
        flag(
            "too_few_key_points",
            "warn" if len(key_points) >= 2 else "fail",
            f"Only {len(key_points)} key point(s); target {limits['key_points'][0]}-"
            f"{limits['key_points'][1]}.",
        )
    elif len(key_points) > limits["key_points"][1]:
        flag(
            "too_many_key_points",
            "warn",
            f"{len(key_points)} key points; target at most {limits['key_points'][1]}.",
        )

    # Length
    low, high = limits["acceptable_words"]
    total_words = words["body"]
    if total_words < int(low) or total_words > int(high):
        flag(
            "body_words_fail",
            "fail",
            f"Body is {total_words} words; acceptable range is {low}-{high}.",
            value=total_words,
            range=[low, high],
        )
    elif not limits["body_words"][0] <= total_words <= limits["body_words"][1]:
        flag(
            "body_words_warn",
            "warn",
            f"Body is {total_words} words; target is "
            f"{limits['body_words'][0]}-{limits['body_words'][1]}.",
            value=total_words,
            range=limits["body_words"],
        )

    section_specs = (
        ("lead", "lead_words", 10),
        ("what_happened", "what_happened_words", 40),
        ("why_it_matters", "why_it_matters_words", 25),
    )
    for section, key, pad in section_specs:
        text = str(brief.get(section) or "")
        if not text:
            continue
        status = _range_status(words[section], limits[key], warn_pad=pad)
        if status != "ok":
            flag(
                f"{section}_words_{status}",
                status,
                f"{section.replace('_', ' ').title()} is {words[section]} words; "
                f"target {limits[key][0]}-{limits[key][1]}.",
                value=words[section],
                range=limits[key],
            )
    if words["lead_sentences"] > 2:
        flag(
            "lead_too_many_sentences",
            "warn",
            f"Lead has {words['lead_sentences']} sentences; target 1-2.",
        )
    headline_status = _range_status(
        words["headline"], limits["headline_words"], warn_pad=2
    )
    if headline_status == "fail" and words["headline"] >= 2:
        flag(
            "headline_length_warn",
            "warn",
            f"Headline is {words['headline']} words; target 4-16.",
        )
    elif words["headline"] and words["headline"] < 2:
        flag("headline_too_short", "fail", "Headline is a single word.")

    # Expected facts
    matched: list[str] = []
    missing: list[str] = []
    for fact in expected_facts:
        fact_id = str(fact.get("id") or fact.get("text") or "")
        if fact_present(fact, full_text):
            matched.append(fact_id)
        else:
            missing.append(fact_id)
    coverage = len(matched) / len(expected_facts) if expected_facts else 1.0
    if coverage < float(limits["fact_coverage_review"]):
        flag(
            "facts_missing",
            "fail",
            f"Only {len(matched)}/{len(expected_facts)} expected facts are present "
            f"({coverage:.0%}).",
            missing=missing,
        )
    elif coverage < float(limits["fact_coverage_pass"]):
        flag(
            "facts_incomplete",
            "warn",
            f"{len(matched)}/{len(expected_facts)} expected facts are present "
            f"({coverage:.0%}); target at least {limits['fact_coverage_pass']:.0%}.",
            missing=missing,
        )

    # Grounding
    source_numbers = numbers_in(source_text) | numbers_in(
        json.dumps(context, ensure_ascii=False)
    )
    brief_numbers = numbers_in(prose)
    caveat_numbers = numbers_in("\n".join(caveats))
    unsupported = sorted(brief_numbers - source_numbers)
    declared = [number for number in unsupported if number in caveat_numbers]
    undeclared = [number for number in unsupported if number not in caveat_numbers]
    if undeclared:
        flag(
            "unsupported_numbers",
            "warn" if len(undeclared) == 1 else "fail",
            f"{len(undeclared)} number(s) do not appear in the source or extraction "
            "and are not marked in caveats.",
            numbers=undeclared,
        )
    if declared:
        flag(
            "declared_unsupported_numbers",
            "warn",
            f"{len(declared)} unsupported number(s) are disclosed in caveats.",
            numbers=declared,
        )

    bad_quotes = [
        quote
        for quote in quoted_spans(prose)
        if not _quote_supported(quote, source_text)
    ]
    if bad_quotes:
        flag(
            "unsupported_quotes",
            "fail",
            f"{len(bad_quotes)} quotation(s) could not be found in the source.",
            quotes=bad_quotes,
        )

    found_forbidden = [
        claim for claim in forbidden if keyword_present(claim, full_text)
    ]
    if found_forbidden:
        flag(
            "forbidden_claims",
            "fail",
            f"{len(found_forbidden)} forbidden claim(s) appear in the brief.",
            claims=found_forbidden,
        )

    uncertainties = context.get("uncertainties") or []
    if uncertainties and not caveats:
        flag(
            "missing_caveats",
            "warn",
            f"The extraction lists {len(uncertainties)} uncertainty item(s) but the "
            "brief has no caveats.",
        )

    # Tone
    first_person = _FIRST_PERSON_RE.findall(full_text)
    if first_person:
        flag(
            "first_person",
            "warn",
            "The brief uses first-person language.",
            matches=sorted(set(first_person)),
        )
    headline_clickbait = [
        term for term in _CLICKBAIT if keyword_present(term, headline)
    ]
    body_clickbait = [
        term
        for term in _CLICKBAIT
        if term not in headline_clickbait and keyword_present(term, body)
    ]
    if headline_clickbait:
        flag(
            "clickbait_headline",
            "fail",
            "The headline uses clickbait language.",
            matches=headline_clickbait,
        )
    if body_clickbait:
        flag(
            "clickbait_body",
            "warn",
            "The body uses clickbait language.",
            matches=body_clickbait,
        )
    opinion = [term for term in _OPINION if keyword_present(term, prose)]
    if opinion:
        flag(
            "opinion_language",
            "warn",
            "The brief uses judgmental language.",
            matches=opinion,
        )
    speculation = [term for term in _SPECULATION if keyword_present(term, prose)]
    if speculation:
        flag(
            "speculation",
            "warn",
            "The brief uses speculative phrasing.",
            matches=speculation,
        )
    if "!" in headline:
        flag("headline_exclamation", "warn", "The headline contains an exclamation mark.")
    if "!" in body:
        flag("body_exclamation", "warn", "The body contains an exclamation mark.")
    if headline.strip().endswith("?"):
        flag("headline_question", "warn", "The headline is a question.")
    if _EMOJI_RE.search(full_text):
        flag("emoji", "warn", "The brief contains an emoji.")

    lead_tokens = _tokens(lead)
    what_tokens = _tokens(what_happened)
    if len(lead_tokens) >= 8 and _contains_sequence(what_tokens, lead_tokens[:8]):
        flag(
            "repeats_lead",
            "warn",
            "what_happened repeats the opening of the lead.",
        )

    # Score
    length_flags = [
        entry
        for entry in flags
        if entry["code"].startswith(("body_words", "lead_words", "what_happened_words",
                                     "why_it_matters_words", "headline_"))
    ]
    style_flags = [
        entry
        for entry in flags
        if entry["code"] in {
            "first_person", "clickbait_headline", "clickbait_body", "opinion_language",
            "speculation", "headline_exclamation", "body_exclamation",
            "headline_question", "emoji", "repeats_lead", "too_few_key_points",
            "too_many_key_points", "lead_too_many_sentences", "missing_caveats",
            "missing_headline", "missing_lead", "missing_what_happened",
            "missing_why_it_matters",
        }
    ]
    grounding_flags = [
        entry
        for entry in flags
        if entry["code"] in {
            "unsupported_numbers", "declared_unsupported_numbers",
            "unsupported_quotes", "forbidden_claims",
        }
    ]
    length_points = 20 - sum(
        12 if entry["severity"] == "fail" else 5 for entry in length_flags
    )
    style_points = 20 - sum(
        8 if entry["severity"] == "fail" else 2 for entry in style_flags
    )
    grounding_points = 25 - sum(
        25 if entry["severity"] == "fail" and entry["code"] in {
            "unsupported_quotes", "forbidden_claims"
        } else 7 if entry["severity"] == "fail" else 3
        for entry in grounding_flags
    )
    score = (
        max(0, length_points)
        + round(35 * coverage)
        + max(0, grounding_points)
        + max(0, style_points)
    )
    score = max(0, min(100, score))

    if any(entry["severity"] == "fail" for entry in flags):
        verdict = "fail"
    elif any(entry["severity"] == "warn" for entry in flags) or score < 85:
        verdict = "review"
    else:
        verdict = "pass"

    return {
        "verdict": verdict,
        "score": score,
        "sections": words,
        "facts": {
            "expected": len(expected_facts),
            "matched": matched,
            "missing": missing,
            "coverage": round(coverage, 3),
        },
        "grounding": {
            "unsupported_numbers": undeclared,
            "declared_unsupported_numbers": declared,
            "unsupported_quotes": bad_quotes,
            "forbidden_claims": found_forbidden,
            "uncertainties": len(uncertainties),
            "caveats": len(caveats),
        },
        "tone": {
            "first_person": sorted(set(first_person)),
            "clickbait": headline_clickbait + body_clickbait,
            "opinion": opinion,
            "speculation": speculation,
        },
        "flags": flags,
    }


# -- runner ----------------------------------------------------------------


def select_cases(
    golden: GoldenSet,
    *,
    case_ids: Iterable[str] | None = None,
    limit: int = 1,
) -> list[GoldenCase]:
    wanted = [case_id for case_id in (case_ids or []) if case_id]
    if wanted:
        known = {case.case_id: case for case in golden.cases}
        unknown = [case_id for case_id in wanted if case_id not in known]
        if unknown:
            raise EvaluationError(
                "unknown case id(s): " + ", ".join(unknown)
            )
        selected = [known[case_id] for case_id in wanted]
        return selected if limit <= 0 else selected[:limit]
    if limit <= 0:
        return list(golden.cases)
    return list(golden.cases[:limit])


def _case_dict(case: GoldenCase) -> dict[str, Any]:
    return {
        "case_id": case.case_id,
        "domain": case.domain,
        "expected_facts": list(case.expected_facts),
        "forbidden_claims": list(case.forbidden_claims),
    }


def run_case(
    case: GoldenCase,
    settings: Settings,
    client: Any,
    *,
    thresholds: dict[str, Any],
) -> dict[str, Any]:
    now = utc_now()
    snapshots = [load_article(path) for path in case.article_paths]
    connection, repo, event = build_case_repo(case, snapshots, now=now)
    try:
        result = generate_event_brief(repo, settings, event, client, now=now)
        row = repo.brief_for_event(str(event["event_id"]))
        if result.get("status") != "ok" or row is None:
            return {
                "case_id": case.case_id,
                "domain": case.domain,
                "event_id": str(event["event_id"]),
                "status": "failed",
                "error": result.get("error") or "brief generation did not complete",
                "style_notes": list(case.style_notes),
            }
        brief = brief_from_row(row)
        try:
            context = json.loads(row.get("context_json") or "{}")
        except json.JSONDecodeError:
            context = {}
        source_text = "\n\n".join(
            str(snapshot.get("cleaned_text") or "") for snapshot in snapshots
        )
        scoring = score_brief(
            brief,
            context=context,
            source_text=source_text,
            case=case,
            thresholds=thresholds,
        )
        return {
            "case_id": case.case_id,
            "domain": case.domain,
            "event_id": str(event["event_id"]),
            "status": "ok",
            "brief_id": row.get("brief_id"),
            "prompt_version": row.get("prompt_version"),
            "style_notes": list(case.style_notes),
            "brief": brief,
            "context": context,
            "scoring": scoring,
            "metrics": result.get("metrics") or {},
        }
    finally:
        connection.close()


def run_evaluation(
    settings: Settings,
    golden: GoldenSet,
    *,
    case_ids: Iterable[str] | None = None,
    limit: int = 1,
    dry_run: bool = False,
    client: Any | None = None,
) -> dict[str, Any]:
    cases = select_cases(golden, case_ids=case_ids, limit=limit)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    started_at = utc_now()
    clock = time.monotonic()
    report: dict[str, Any] = {
        "run_id": run_id,
        "version": 1,
        "command": "evaluate",
        "dry_run": dry_run,
        "started_at": started_at,
        "model": settings.model,
        "prompt_versions": {
            "extraction": EXTRACTION_PROMPT_VERSION,
            "brief": BRIEF_PROMPT_VERSION,
        },
        "golden_set": str(golden.path),
        "thresholds": golden.thresholds,
        "cases_requested": len(cases),
        "cases_run": 0,
        "cases_passed": 0,
        "cases_review": 0,
        "cases_failed": 0,
        "score": None,
        "aborted": "",
        "cases": [],
    }

    if dry_run:
        for case in cases:
            report["cases"].append(
                {
                    "case_id": case.case_id,
                    "domain": case.domain,
                    "status": "planned",
                    "event_title": case.event_title,
                    "articles": [path.name for path in case.article_paths],
                    "expected_facts": len(case.expected_facts),
                    "style_notes": list(case.style_notes),
                }
            )
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - clock, 2)
        return report

    client = client or model_client(
        settings, agent="evaluator", stage="brief"
    )
    ensure = getattr(client, "ensure_ready", None)
    if callable(ensure):
        try:
            status = ensure()
        except OllamaError as exc:
            report["aborted"] = str(exc)
            report["status"] = "failed"
            report["finished_at"] = utc_now()
            report["duration_seconds"] = round(time.monotonic() - clock, 2)
            return report
        report["ollama"] = {
            "base_url": status.get("base_url"),
            "version": status.get("version"),
            "model": status.get("model"),
        }

    for case in cases:
        try:
            result = run_case(case, settings, client, thresholds=golden.thresholds)
        except InsufficientMemory as exc:
            report["cases"].append(
                {
                    "case_id": case.case_id,
                    "domain": case.domain,
                    "status": "skipped_low_ram",
                    "error": str(exc),
                }
            )
            report["aborted"] = str(exc)
            break
        except (OllamaUnavailable, OllamaModelMissing) as exc:
            report["cases"].append(
                {
                    "case_id": case.case_id,
                    "domain": case.domain,
                    "status": "failed",
                    "error": str(exc),
                }
            )
            report["aborted"] = str(exc)
            break
        except (OllamaError, ValueError, EvaluationError) as exc:
            report["cases"].append(
                {
                    "case_id": case.case_id,
                    "domain": case.domain,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            report["cases_failed"] += 1
            continue
        report["cases"].append(result)
        if result.get("status") != "ok" or not result.get("scoring"):
            report["cases_failed"] += 1
            continue
        report["cases_run"] += 1
        verdict = result["scoring"]["verdict"]
        if verdict == "pass":
            report["cases_passed"] += 1
        elif verdict == "review":
            report["cases_review"] += 1
        else:
            report["cases_failed"] += 1

    completed = [
        case["scoring"]
        for case in report["cases"]
        if case.get("status") == "ok" and case.get("scoring")
    ]
    if completed:
        report["score"] = round(
            sum(item["score"] for item in completed) / len(completed), 1
        )
    report["finished_at"] = utc_now()
    report["duration_seconds"] = round(time.monotonic() - clock, 2)
    if report["aborted"] and report["cases_run"] == 0:
        report["status"] = "failed"
    elif report["aborted"] or report["cases_failed"]:
        report["status"] = "partial"
    elif report["cases_review"]:
        report["status"] = "review"
    else:
        report["status"] = "ok"
    return report


# -- reporting -------------------------------------------------------------


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _brief_markdown(case: dict[str, Any]) -> list[str]:
    brief = case.get("brief") or {}
    lines = [f"### {_cell(brief.get('headline') or '(no headline)')}", ""]
    if brief.get("lead"):
        lines += [str(brief["lead"]), ""]
    if brief.get("what_happened"):
        lines += ["#### What happened", "", str(brief["what_happened"]), ""]
    if brief.get("why_it_matters"):
        lines += ["#### Why it matters", "", str(brief["why_it_matters"]), ""]
    if brief.get("key_points"):
        lines += ["#### Key points", ""]
        lines += [f"- {item}" for item in brief["key_points"]]
        lines.append("")
    if brief.get("caveats"):
        lines += ["#### Caveats", ""]
        lines += [f"- {item}" for item in brief["caveats"]]
        lines.append("")
    return lines


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# LexBrief evaluation report",
        "",
        f"- Run: `{report.get('run_id')}`",
        f"- Started: {report.get('started_at')} (finished {report.get('finished_at')})",
        f"- Model: `{report.get('model')}`",
        "- Prompts: `{}` + `{}`".format(
            report.get("prompt_versions", {}).get("extraction", "?"),
            report.get("prompt_versions", {}).get("brief", "?"),
        ),
        f"- Golden set: `{report.get('golden_set')}`",
        f"- Result: **{report.get('status')}** "
        f"({report.get('cases_passed', 0)} pass, "
        f"{report.get('cases_review', 0)} review, "
        f"{report.get('cases_failed', 0)} fail"
        + (f", mean score {report['score']}" if report.get("score") is not None else "")
        + ")",
        "",
    ]
    if report.get("aborted"):
        lines += [f"> Aborted: {report['aborted']}", ""]
    lines += [
        "## Summary",
        "",
        "| Case | Domain | Verdict | Score | Words | Facts | Flags |",
        "| --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    for case in report.get("cases", []):
        if case.get("status") != "ok":
            lines.append(
                f"| {_cell(case.get('case_id'))} | {_cell(case.get('domain'))} | "
                f"{_cell(case.get('status'))} | — | — | — | "
                f"{_cell(case.get('error', ''))} |"
            )
            continue
        scoring = case["scoring"]
        facts = scoring["facts"]
        lines.append(
            f"| {_cell(case['case_id'])} | {_cell(case['domain'])} | "
            f"**{scoring['verdict']}** | {scoring['score']} | "
            f"{scoring['sections']['body']} | "
            f"{len(facts['matched'])}/{facts['expected']} | "
            f"{len(scoring['flags'])} |"
        )
    lines.append("")

    for case in report.get("cases", []):
        lines += [f"## {case['case_id']}", ""]
        if case.get("status") != "ok":
            lines += [
                f"Status: `{case.get('status')}`"
                + (f" — {case['error']}" if case.get("error") else ""),
                "",
            ]
            continue
        scoring = case["scoring"]
        sections = scoring["sections"]
        facts = scoring["facts"]
        grounding = scoring["grounding"]
        lines += [
            f"Verdict **{scoring['verdict']}**, score **{scoring['score']}/100**.",
            "",
            "| Section | Words |",
            "| --- | ---: |",
            f"| Lead | {sections['lead']} |",
            f"| What happened | {sections['what_happened']} |",
            f"| Why it matters | {sections['why_it_matters']} |",
            f"| **Body** | **{sections['body']}** |",
            f"| Headline | {sections['headline']} |",
            "",
            f"Facts: {len(facts['matched'])}/{facts['expected']} "
            f"({facts['coverage']:.0%}).",
        ]
        if facts["missing"]:
            lines.append("Missing: " + ", ".join(f"`{item}`" for item in facts["missing"]))
        if grounding["unsupported_numbers"]:
            lines.append(
                "Unsupported numbers: "
                + ", ".join(grounding["unsupported_numbers"])
            )
        if grounding["declared_unsupported_numbers"]:
            lines.append(
                "Declared in caveats: "
                + ", ".join(grounding["declared_unsupported_numbers"])
            )
        if grounding["unsupported_quotes"]:
            lines.append(
                "Unsupported quotes: "
                + "; ".join(f"“{quote}”" for quote in grounding["unsupported_quotes"])
            )
        if grounding["forbidden_claims"]:
            lines.append(
                "Forbidden claims: " + "; ".join(grounding["forbidden_claims"])
            )
        lines.append("")
        if scoring["flags"]:
            lines += ["### Flags", ""]
            for entry in scoring["flags"]:
                lines.append(
                    f"- **{entry['severity']}** `{entry['code']}` — {entry['message']}"
                )
            lines.append("")
        if case.get("style_notes"):
            lines += ["### Style notes", ""]
            lines += [f"- {note}" for note in case["style_notes"]]
            lines.append("")
        lines += _brief_markdown(case)
        sources = (case.get("brief") or {}).get("source_article_ids") or []
        if sources:
            lines += ["Sources: " + ", ".join(sources), ""]
    return "\n".join(lines).rstrip() + "\n"


def save_reports(
    report: dict[str, Any],
    settings: Settings,
    *,
    output: Path | str | None = None,
    markdown: bool = True,
) -> dict[str, str]:
    if output is None:
        directory = (settings.reports_root / "evaluation").resolve()
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / f"{report['run_id']}.json"
        latest_json = directory / "latest.json"
        latest_md = directory / "latest.md"
    else:
        json_path = Path(output).resolve()
        json_path.parent.mkdir(parents=True, exist_ok=True)
        latest_json = None
        latest_md = None
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    written = {"json": str(json_path)}
    if markdown:
        md_path = json_path.with_suffix(".md")
        md_path.write_text(render_markdown(report), encoding="utf-8")
        written["markdown"] = str(md_path)
        if latest_md is not None:
            latest_md.write_text(render_markdown(report), encoding="utf-8")
            written["latest_markdown"] = str(latest_md)
    if latest_json is not None:
        latest_json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        written["latest_json"] = str(latest_json)
    return written
