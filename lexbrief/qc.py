"""Quality control, risk routing and the human review queue (spec §10.1–§10.3).

Quality control is a pipeline of **independent gates**, never a single self-approval:

* **factual** — every material claim in the evidence ledger is verified, or a conflicting
  claim is explicitly surfaced in the draft's caveats; claims requiring a primary source
  (legal propositions) cannot pass on commentary alone; legal propositions carry a locator.
* **citation** — every material claim has a supporting citation link, no link contradicts
  its claim, no linked citation is ``not_found`` or ``unverified``, and a supporting link
  carries the quote it was checked against.
* **editorial** — a headline and lead exist, the headline is not sensational, unsupported
  certainty is not asserted, analysis is labelled, there is no repeated sentence, and the
  prose is not shouting or unreadably long-winded.
* **technical** — required fields and metadata types are valid, no placeholder text
  remains, links are well formed, format/platform character limits are met and a website
  item has a slug.
* **rights** — no unverified allegation, no private identifiers, no substantial
  reproduction, required disclosures for flagged risk classes, and allegation wording.

Every gate has its own stored row in ``qc_gates`` (FR-039). For non-blocked drafts the
eight §10.3 scores are recorded independently in ``qc_scores``; **a hard failure overrides
every score** (FR-040): the decision is computed from gate hard-fail flags and the risk
class first and only then from scores, and no average is ever taken across gates.

Risk routing follows §10.2: ``low`` may be eligible for owner-configured autopilot after
QC passes; ``medium`` and ``high`` go to the human review queue; ``blocked`` may never be
published and needs remediation. :func:`publish_precheck` is the single question a
publishing path asks before a draft leaves the machine; a high-risk draft without an
approved queue decision is refused there.

Nothing in this module calls a model or the network: every check reads stored rows.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any, Iterable

from lexbrief.content import lifecycle
from lexbrief.content.items import ContentStore
from lexbrief.evidence.ledger import (
    KIND_ALLEGATION,
    KIND_ANALYSIS,
    KIND_FACTUAL,
    KIND_LEGAL,
    KIND_NUMERIC,
    KIND_QUOTE,
    KIND_UNCERTAIN,
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    SUPPORTS,
    CONTRADICTS,
    EvidenceLedger,
)
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, review as editorial_review
from lexbrief.sysinfo import utc_now

__all__ = [
    "GATES",
    "SCORE_METRICS",
    "RISK_CLASSES",
    "DECISIONS",
    "DEFAULT_POLICY_VERSION",
    "DEFAULT_THRESHOLDS",
    "QCError",
    "QCPublishBlocked",
    "draft_text",
    "classify_risk",
    "gate_factual",
    "gate_citation",
    "gate_editorial",
    "gate_technical",
    "gate_rights",
    "register_policy",
    "active_policy",
    "run_qc",
    "get_run",
    "latest_run",
    "gates_for",
    "scores_for",
    "review_queue",
    "claim_review",
    "resolve_review",
    "review_decision",
    "publish_precheck",
    "require_publishable",
    "queue_summary",
]

#: The five independent gates (FR-039), in the order they are stored and reported.
GATES: tuple[str, ...] = ("factual", "citation", "editorial", "technical", "rights")

#: The eight independent §10.3 scores. They are recorded side by side and never averaged.
SCORE_METRICS: tuple[str, ...] = (
    "factual_support",
    "citation_accuracy",
    "relevance",
    "clarity",
    "originality",
    "brand_fit",
    "format_compliance",
    "risk",
)

#: §10.2 risk classes.
RISK_CLASSES: tuple[str, ...] = ("low", "medium", "high", "blocked")

#: QC decisions. ``pass`` is the only one a publishing path may act on without an owner
#: decision; ``human_review`` needs an approved queue entry; ``blocked`` may never publish.
DECISIONS: tuple[str, ...] = ("pass", "human_review", "blocked")

DEFAULT_POLICY_VERSION = "qc-policy-v1"

#: Built-in floor per metric, used only when no calibrated policy row is registered.
DEFAULT_THRESHOLDS: dict[str, float] = {
    "factual_support": 0.8,
    "citation_accuracy": 0.8,
    "relevance": 0.6,
    "clarity": 0.6,
    "originality": 0.7,
    "brand_fit": 0.6,
    "format_compliance": 0.8,
    "risk": 0.7,
}

#: Claim kinds that carry a factual assertion and therefore need evidence.
MATERIAL_KINDS: tuple[str, ...] = (
    KIND_FACTUAL,
    KIND_NUMERIC,
    KIND_QUOTE,
    KIND_LEGAL,
    KIND_ALLEGATION,
)

#: Caveat phrases that count as surfacing a conflicting source (§10.1).
CONFLICT_MARKERS: tuple[str, ...] = (
    "conflict",
    "dispute",
    "differ",
    "disagree",
    "disputed",
    "contested",
    "contradict",
)

#: Headline words that mislead or sensationalise.
SENSATIONAL_TERMS: tuple[str, ...] = (
    "shocking",
    "you won't believe",
    "you wont believe",
    "slams",
    "bombshell",
    "explosive",
    "must see",
    "click here",
    "horrifying",
    "terrifying",
    "insane",
    "unbelievable",
)

#: Phrases asserting certainty without support.
CERTAINTY_PHRASES: tuple[str, ...] = (
    "proves",
    "definitely",
    "certainly",
    "undoubtedly",
    "beyond doubt",
    "undeniable",
    "conclusively",
)

#: Markers that separate analysis/opinion from reported fact.
ANALYSIS_MARKERS: tuple[str, ...] = (
    "analysis",
    "opinion",
    "interpretation",
    "commentary",
    "view",
)

#: Template leftovers that mean a draft is not finished.
PLACEHOLDER_MARKERS: tuple[str, ...] = (
    "{{",
    "}}",
    "todo",
    "tbd",
    "lorem ipsum",
    "placeholder",
)

#: Case-insensitive public-data markers in the draft text.
AADHAAR_RE = re.compile(r"(?<!\d)\d{4}\s\d{4}\s\d{4}(?!\d)")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+91[-\s]?)?[6-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
URL_RE = re.compile(r"https?://[^\s<>)\"']+")
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]*")

#: Personal-biography markers that raise the risk class to high (§10.2).
PERSONAL_BIO_MARKERS: tuple[str, ...] = (
    "biography",
    "personal life",
    "born on",
    "married to",
    "family history",
)

#: Per-format character ceilings used by the technical gate (deterministic, documented).
FORMAT_CHAR_LIMITS: dict[str, int] = {
    "x_thread": 280,
    "threads_post": 500,
    "instagram_reel": 2200,
    "instagram_carousel": 2200,
    "linkedin_post": 3000,
    "youtube_shorts": 5000,
    "facebook_post": 63206,
    "youtube_documentary": 50000,
    "newsletter_draft": 50000,
    "website_article": 100000,
    "linkedin_carousel": 3000,
}

#: Findings that turn a risk class into ``blocked`` (§10.2).
BLOCKING_CODES: frozenset[str] = frozenset(
    {
        "unsupported_allegation",
        "personal_identifier_detected",
        "substantial_reproduction",
        "missing_synthetic_media_disclosure",
        "criminal_allegation_not_framed",
        "allegation_not_framed",
        "primary_source_required",
        "citation_contradicts_claim",
    }
)


class QCError(ValueError):
    """A QC request that cannot be honoured (unknown item, no content, bad input)."""


class QCPublishBlocked(ValueError):
    """A publishing precheck refused: no QC, a blocked draft, or review not approved."""

    def __init__(self, message: str, *, code: str = "qc_blocked") -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _json_loads(raw: Any, fallback: Any) -> Any:
    try:
        value = json.loads(raw if raw not in (None, "") else json.dumps(fallback))
    except (TypeError, ValueError):
        return fallback
    return value


def _word_count(text: str) -> int:
    return len([word for word in re.split(r"\s+", text or "") if word.strip()])


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_RE.findall(text or "") if part.strip()]


def draft_text(version: dict[str, Any]) -> str:
    """All prose of a content version in reading order."""
    parts = [
        str(version.get("headline") or ""),
        str(version.get("lead") or ""),
        str(version.get("what_happened") or ""),
        str(version.get("body") or ""),
        str(version.get("why_it_matters") or ""),
    ]
    for key in ("key_points", "caveats"):
        values = version.get(key)
        if isinstance(values, list):
            parts.extend(str(item) for item in values)
    return "\n".join(part for part in parts if part).strip()


def _content_digest(version: dict[str, Any]) -> str:
    payload = "\n".join(
        str(version.get(field) or "")
        for field in ("headline", "lead", "what_happened", "body", "why_it_matters")
    )
    lists = json.dumps(
        [version.get("key_points") or [], version.get("caveats") or []],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256((payload + "\n" + lists).encode("utf-8")).hexdigest()


def _normalise_flags(flags: Any) -> list[str]:
    if flags is None:
        return []
    if isinstance(flags, str) or not isinstance(flags, Iterable):
        raise QCError("risk_flags must be a list of known flags")
    clean: list[str] = []
    for flag in flags:
        value = str(flag or "").strip().lower()
        if value not in editorial_review.RISK_FLAGS:
            raise QCError(f"unknown risk flag {value!r}")
        if value not in clean:
            clean.append(value)
    return clean


def _campaign_flags_for_item(conn: sqlite3.Connection, item_id: str) -> set[str]:
    """Risk flags of any campaign whose ``detail_json.content_refs`` names this item."""
    rows = conn.execute(
        "SELECT risk_flags_json, detail_json FROM campaigns"
    ).fetchall()
    found: set[str] = set()
    for row in rows:
        detail = _json_loads(row["detail_json"], {})
        if not isinstance(detail, dict):
            continue
        refs = detail.get("content_refs")
        if not isinstance(refs, list):
            continue
        mentioned = any(
            isinstance(ref, dict) and str(ref.get("item_id") or "").strip() == item_id
            for ref in refs
        )
        if not mentioned:
            continue
        flags = _json_loads(row["risk_flags_json"], [])
        if isinstance(flags, list):
            found.update(
                str(flag)
                for flag in flags
                if str(flag) in editorial_review.RISK_FLAGS
            )
    return found


def _gate(name: str, findings: list[dict[str, Any]], checks_run: int) -> dict[str, Any]:
    return {
        "gate": name,
        "status": "fail" if findings else "pass",
        "hard_fail": any(bool(item.get("hard")) for item in findings),
        "checks_run": int(checks_run),
        "findings": findings,
    }


def _finding(
    code: str, detail: str, *, hard: bool = False, claim_id: str = ""
) -> dict[str, Any]:
    entry: dict[str, Any] = {"code": code, "detail": detail[:400], "hard": bool(hard)}
    if claim_id:
        entry["claim_id"] = claim_id
    return entry


def _is_commentary(citation: dict[str, Any]) -> bool:
    haystack = " ".join(
        str(citation.get(field) or "")
        for field in ("source", "domain", "notes", "publisher")
    ).lower()
    return "commentary" in haystack


def _link_supports(link: dict[str, Any]) -> bool:
    return str(link.get("support") or "") == SUPPORTS


def _conflict_surfaced(claim: dict[str, Any], version: dict[str, Any]) -> bool:
    caveats = version.get("caveats") or []
    caveat_text = " ".join(str(item) for item in caveats).lower()
    if any(marker in caveat_text for marker in CONFLICT_MARKERS):
        return True
    claim_text = str(claim.get("text") or "").strip().lower()
    return bool(claim_text) and claim_text in caveat_text


# ---------------------------------------------------------------------------
# The five independent gates
# ---------------------------------------------------------------------------


def gate_factual(
    version: dict[str, Any],
    claims: list[dict[str, Any]],
    links_by_claim: dict[str, list[dict[str, Any]]],
    citations: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Factual and evidence gate (§10.1)."""
    findings: list[dict[str, Any]] = []
    checks = 0
    material = [claim for claim in claims if claim.get("kind") in MATERIAL_KINDS]
    if not material:
        checks += 1
        findings.append(
            _finding(
                "no_claims_tracked",
                "the evidence ledger has no material claims for this item",
            )
        )
    for claim in material:
        checks += 1
        cid = str(claim.get("claim_id") or "")
        kind = str(claim.get("kind") or "")
        status = str(claim.get("status") or STATUS_UNVERIFIED)
        if status == STATUS_VERIFIED:
            continue
        if status == STATUS_CONFLICTING:
            if not _conflict_surfaced(claim, version):
                findings.append(
                    _finding(
                        "conflicting_claim_not_surfaced",
                        f"conflicting {kind} claim is not surfaced in the draft caveats",
                        claim_id=cid,
                    )
                )
            continue
        if status == STATUS_REQUIRES_HUMAN_REVIEW:
            findings.append(
                _finding(
                    "claim_requires_human_review",
                    f"{kind} claim is marked requires_human_review",
                    claim_id=cid,
                )
            )
            continue
        hard = kind == KIND_ALLEGATION
        findings.append(
            _finding(
                "unsupported_material_claim",
                f"{kind} claim is {status}",
                hard=hard,
                claim_id=cid,
            )
        )
    # Legal propositions: a locator and a non-commentary source are required.
    for claim in material:
        if claim.get("kind") != KIND_LEGAL:
            continue
        checks += 1
        cid = str(claim.get("claim_id") or "")
        supporting = [
            link for link in links_by_claim.get(cid, []) if _link_supports(link)
        ]
        if not any(str(link.get("locator") or "").strip() for link in supporting):
            findings.append(
                _finding(
                    "legal_proposition_without_locator",
                    "a legal proposition needs a citation locator (section/version/date)",
                    claim_id=cid,
                )
            )
        if supporting and all(
            _is_commentary(citations.get(str(link.get("citation_id") or ""), {}))
            for link in supporting
        ):
            findings.append(
                _finding(
                    "primary_source_required",
                    "a legal proposition cannot pass on commentary alone",
                    hard=True,
                    claim_id=cid,
                )
            )
    return _gate("factual", findings, checks)


def gate_citation(
    claims: list[dict[str, Any]],
    links_by_claim: dict[str, list[dict[str, Any]]],
    citations: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Citation gate (§10.1): the citation must actually support the attached proposition."""
    findings: list[dict[str, Any]] = []
    checks = 0
    material = [claim for claim in claims if claim.get("kind") in MATERIAL_KINDS]
    if material and not citations:
        checks += 1
        findings.append(
            _finding("no_citations", "material claims exist but no citation is linked")
        )
    for claim in material:
        cid = str(claim.get("claim_id") or "")
        kind = str(claim.get("kind") or "")
        links = links_by_claim.get(cid, [])
        checks += 1
        supporting = [link for link in links if _link_supports(link)]
        if not supporting:
            findings.append(
                _finding(
                    "claim_without_supporting_citation",
                    f"{kind} claim has no supporting citation link",
                    hard=kind in (KIND_ALLEGATION, KIND_LEGAL),
                    claim_id=cid,
                )
            )
        for link in links:
            checks += 1
            citation = citations.get(str(link.get("citation_id") or ""), {})
            if str(link.get("support") or "") == CONTRADICTS:
                findings.append(
                    _finding(
                        "citation_contradicts_claim",
                        "the linked citation contradicts the claim it is attached to",
                        hard=True,
                        claim_id=cid,
                    )
                )
                continue
            status = str(
                citation.get("verification_status")
                or link.get("citation_verification_status")
                or "unverified"
            )
            if status == "not_found":
                findings.append(
                    _finding(
                        "citation_not_found",
                        "a linked citation could not be found at its source",
                        hard=True,
                        claim_id=cid,
                    )
                )
            elif status == "unverified":
                findings.append(
                    _finding(
                        "citation_unverified",
                        "a linked citation has not been checked against its source text",
                        claim_id=cid,
                    )
                )
            if _link_supports(link) and not (
                str(citation.get("quote") or "").strip()
                or str(link.get("quote") or "").strip()
            ):
                findings.append(
                    _finding(
                        "citation_quote_missing",
                        "a supporting link carries no quote from its source",
                        claim_id=cid,
                    )
                )
    return _gate("citation", findings, checks)


def gate_editorial(
    version: dict[str, Any], claims: list[dict[str, Any]]
) -> dict[str, Any]:
    """Editorial gate (§10.1): headline, certainty, labelling, repetition, readability."""
    findings: list[dict[str, Any]] = []
    checks = 0
    text = draft_text(version)
    lower = text.lower()
    headline = str(version.get("headline") or "").strip()
    lead = str(version.get("lead") or "").strip()
    body = str(version.get("body") or "").strip()

    checks += 1
    if not headline:
        findings.append(_finding("missing_headline", "the draft has no headline"))
    if not lead:
        checks += 1
        findings.append(_finding("missing_lead", "the draft has no lead"))
    checks += 1
    if not body:
        findings.append(_finding("missing_body", "the draft has no body"))

    checks += 1
    if headline:
        words = re.findall(r"[A-Za-z][A-Za-z'-]*", headline)
        shouting = any(len(word) >= 4 and word.isupper() for word in words)
        if (
            "!" in headline
            or shouting
            or any(term in headline.lower() for term in SENSATIONAL_TERMS)
        ):
            findings.append(
                _finding(
                    "sensational_headline",
                    "the headline is sensational (exclamation, shouting or bait wording)",
                )
            )

    checks += 1
    unsupported = [
        claim
        for claim in claims
        if claim.get("kind") in MATERIAL_KINDS
        and str(claim.get("status") or "") != STATUS_VERIFIED
    ]
    if unsupported and any(phrase in lower for phrase in CERTAINTY_PHRASES):
        findings.append(
            _finding(
                "unsupported_certainty",
                "certainty is asserted while a material claim is not verified",
            )
        )

    checks += 1
    analysis_claims = [
        claim for claim in claims if claim.get("kind") == KIND_ANALYSIS
    ]
    if analysis_claims and not any(marker in lower for marker in ANALYSIS_MARKERS):
        findings.append(
            _finding(
                "analysis_not_labelled",
                "analysis or opinion is present but not labelled as analysis",
            )
        )

    checks += 1
    sentences = _sentences(text)
    seen: set[str] = set()
    repeated = False
    for sentence in sentences:
        normal = re.sub(r"\s+", " ", sentence.strip().lower())
        if len(normal) <= 25:
            continue
        if normal in seen:
            repeated = True
            break
        seen.add(normal)
    if repeated:
        findings.append(
            _finding("repetition_detected", "a sentence is repeated verbatim")
        )

    checks += 1
    words_total = _word_count(text)
    if words_total < 30:
        findings.append(
            _finding(
                "too_short",
                f"the draft is {words_total} words; 30 is the floor for a full piece",
            )
        )
    sentence_words = [_word_count(sentence) for sentence in sentences] or [0]
    average = sum(sentence_words) / max(1, len(sentence_words))
    if average > 35 or any(count > 60 for count in sentence_words):
        findings.append(
            _finding(
                "long_sentences",
                f"average sentence length {average:.1f} words exceeds readability bounds",
            )
        )

    checks += 1
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) >= 40 and sum(1 for ch in letters if ch.isupper()) / len(letters) > 0.3:
        findings.append(
            _finding("shouting", "more than 30% of letters are upper case")
        )

    return _gate("editorial", findings, checks)


def gate_technical(
    version: dict[str, Any],
    item: dict[str, Any],
    *,
    format: str = "",
    platform: str = "",
) -> dict[str, Any]:
    """Technical gate (§10.1): limits, format, links, metadata, payload validity."""
    findings: list[dict[str, Any]] = []
    checks = 0
    text = draft_text(version)
    headline = str(version.get("headline") or "").strip()
    body = str(version.get("body") or "").strip()

    checks += 1
    if not headline or not body:
        findings.append(
            _finding(
                "missing_required_field",
                "headline and body are required fields on a content version",
            )
        )

    checks += 1
    for field in ("key_points", "caveats"):
        if not isinstance(version.get(field), list):
            findings.append(
                _finding("invalid_metadata", f"{field} is not a list")
            )

    checks += 1
    lower = text.lower()
    hits = [marker for marker in PLACEHOLDER_MARKERS if marker in lower]
    if hits:
        findings.append(
            _finding(
                "placeholder_content",
                "unfinished placeholder text remains: " + ", ".join(hits),
            )
        )

    checks += 1
    for url in URL_RE.findall(text):
        after = url.split("://", 1)[1]
        host = after.split("/", 1)[0].split("?", 1)[0]
        if "." not in host or host.startswith(".") or host.endswith("."):
            findings.append(
                _finding("malformed_link", f"malformed link: {url}")
            )

    fmt = str(format or "").strip().lower()
    checks += 1
    if fmt and fmt in FORMAT_CHAR_LIMITS:
        limit = FORMAT_CHAR_LIMITS[fmt]
        if fmt == "x_thread":
            posts = [block.strip() for block in text.split("\n\n") if block.strip()]
            longest = max((len(block) for block in posts), default=0)
            if longest > limit:
                findings.append(
                    _finding(
                        "exceeds_format_limit",
                        f"an x_thread post is {longest} characters; limit is {limit}",
                    )
                )
        elif len(text) > limit:
            findings.append(
                _finding(
                    "exceeds_format_limit",
                    f"the draft is {len(text)} characters; {fmt} limit is {limit}",
                )
            )
    elif fmt and fmt not in FORMAT_CHAR_LIMITS:
        findings.append(
            _finding("unknown_format", f"unknown format {fmt!r} for technical QC")
        )

    checks += 1
    if platform == "website" or fmt == "website_article":
        if not str(item.get("slug") or "").strip():
            findings.append(
                _finding("missing_slug", "a website item needs a slug/canonical path")
            )

    return _gate("technical", findings, checks)


def gate_rights(
    version: dict[str, Any],
    claims: list[dict[str, Any]],
    flags: list[str],
) -> dict[str, Any]:
    """Rights and risk gate (§10.1): allegations, private data, reproduction, disclosures."""
    findings: list[dict[str, Any]] = []
    checks = 0
    text = draft_text(version)
    lower = text.lower()

    checks += 1
    for claim in claims:
        if claim.get("kind") != KIND_ALLEGATION:
            continue
        status = str(claim.get("status") or STATUS_UNVERIFIED)
        cid = str(claim.get("claim_id") or "")
        if status != STATUS_VERIFIED:
            findings.append(
                _finding(
                    "unsupported_allegation",
                    "an allegation is not verified",
                    hard=True,
                    claim_id=cid,
                )
            )
        if "alleg" not in lower:
            findings.append(
                _finding(
                    "allegation_not_framed",
                    "an allegation must be framed as an allegation in the draft",
                    hard=True,
                    claim_id=cid,
                )
            )

    checks += 1
    for claim in claims:
        if claim.get("kind") != KIND_QUOTE:
            continue
        if _word_count(str(claim.get("text") or "")) > 90:
            findings.append(
                _finding(
                    "substantial_reproduction",
                    "a quoted passage exceeds 90 words (substantial reproduction risk)",
                    hard=True,
                    claim_id=str(claim.get("claim_id") or ""),
                )
            )

    checks += 1
    if AADHAAR_RE.search(text) or PAN_RE.search(text):
        findings.append(
            _finding(
                "personal_identifier_detected",
                "a government personal identifier (Aadhaar/PAN pattern) appears in the draft",
                hard=True,
            )
        )
    checks += 1
    if PHONE_RE.search(text) or EMAIL_RE.search(text):
        findings.append(
            _finding(
                "contact_detail_present",
                "a phone number or email address appears in the draft",
            )
        )

    checks += 1
    if "financial" in flags:
        if "not investment advice" not in lower and "disclosure" not in lower:
            findings.append(
                _finding(
                    "missing_financial_disclosure",
                    "a financial-risk draft needs a 'not investment advice' or disclosure line",
                )
            )
    checks += 1
    if "synthetic_media" in flags:
        if not any(
            marker in lower
            for marker in ("synthetic", "ai-generated", "ai generated")
        ):
            findings.append(
                _finding(
                    "missing_synthetic_media_disclosure",
                    "synthetic media must be labelled in the text",
                    hard=True,
                )
            )
    checks += 1
    if "criminal_allegation" in flags:
        if "alleg" not in lower:
            findings.append(
                _finding(
                    "criminal_allegation_not_framed",
                    "a criminal-allegation draft must frame the allegation and presumption of innocence",
                    hard=True,
                )
            )
    checks += 1
    if "breaking" in flags:
        if "updated" not in lower and "as of" not in lower and "timestamp" not in lower:
            findings.append(
                _finding(
                    "breaking_update_path_missing",
                    "a breaking-news draft needs an update timestamp or update path",
                )
            )

    return _gate("rights", findings, checks)


# ---------------------------------------------------------------------------
# Risk classification, scores and the decision
# ---------------------------------------------------------------------------


def classify_risk(
    claims: list[dict[str, Any]],
    flags: list[str],
    gate_results: dict[str, dict[str, Any]],
    text: str,
) -> dict[str, Any]:
    """§10.2 routing: low / medium / high / blocked, with the signals that produced it."""
    signals: list[str] = []
    high = False
    medium = False
    for flag in flags:
        signals.append(f"risk_flag:{flag}")
        high = True
    allegation_claims = [c for c in claims if c.get("kind") == KIND_ALLEGATION]
    if allegation_claims:
        high = True
        signals.append("claim:allegation")
    legal_unsettled = [
        c
        for c in claims
        if c.get("kind") == KIND_LEGAL and str(c.get("status") or "") != STATUS_VERIFIED
    ]
    if legal_unsettled:
        high = True
        signals.append("claim:legal_unsettled")
    lower = (text or "").lower()
    if any(marker in lower for marker in PERSONAL_BIO_MARKERS):
        high = True
        signals.append("text:personal_biography")
    if any(c.get("status") == STATUS_CONFLICTING for c in claims):
        medium = True
        signals.append("claim:conflicting")
    if any(c.get("kind") == KIND_UNCERTAIN for c in claims):
        medium = True
        signals.append("claim:uncertain")

    blocking = False
    for gate in gate_results.values():
        for finding in gate.get("findings", []):
            if finding.get("code") in BLOCKING_CODES and finding.get("hard"):
                blocking = True
                signals.append(f"blocked:{finding['code']}")
    if blocking:
        risk_class = "blocked"
    elif high:
        risk_class = "high"
    elif medium:
        risk_class = "medium"
    else:
        risk_class = "low"
    return {"risk_class": risk_class, "signals": sorted(set(signals))}


def _compute_scores(
    version: dict[str, Any],
    item: dict[str, Any],
    claims: list[dict[str, Any]],
    links_by_claim: dict[str, list[dict[str, Any]]],
    citations: dict[str, dict[str, Any]],
    gate_results: dict[str, dict[str, Any]],
    risk_class: str,
    *,
    format: str = "",
    platform: str = "",
) -> dict[str, float]:
    """The eight independent §10.3 scores, each in [0, 1]. Never averaged."""
    text = draft_text(version)
    lower = text.lower()
    material = [claim for claim in claims if claim.get("kind") in MATERIAL_KINDS]

    if not material:
        factual_support = 0.0
        citation_accuracy = 0.0
        relevance = 0.0
    else:
        acceptable = 0
        for claim in material:
            status = str(claim.get("status") or "")
            if status == STATUS_VERIFIED or (
                status == STATUS_CONFLICTING and _conflict_surfaced(claim, version)
            ):
                acceptable += 1
        factual_support = acceptable / len(material)

        supported = 0
        for claim in material:
            cid = str(claim.get("claim_id") or "")
            links = links_by_claim.get(cid, [])
            good = False
            for link in links:
                if not _link_supports(link):
                    continue
                citation = citations.get(str(link.get("citation_id") or ""), {})
                status = str(citation.get("verification_status") or "unverified")
                if status in ("verified", "partial"):
                    good = True
                    break
            if good:
                supported += 1
        citation_accuracy = supported / len(material)

        draft_tokens = {
            token for token in re.findall(r"[a-z]{4,}", lower)
        }
        grounded = 0
        for claim in material:
            tokens = {
                token
                for token in re.findall(
                    r"[a-z]{4,}", str(claim.get("text") or "").lower()
                )
            }
            if tokens & draft_tokens:
                grounded += 1
        relevance = 1.0 if grounded == len(material) else (0.5 if grounded else 0.0)

    sentences = _sentences(text)
    words_total = _word_count(text)
    sentence_words = [_word_count(sentence) for sentence in sentences] or [0]
    average = sum(sentence_words) / max(1, len(sentence_words))
    if words_total < 30:
        clarity = 0.2
    elif average <= 25 and max(sentence_words) <= 45:
        clarity = 1.0
    elif average <= 35 and max(sentence_words) <= 60:
        clarity = 0.7
    else:
        clarity = 0.4

    seen: set[str] = set()
    duplicate = False
    for sentence in sentences:
        normal = re.sub(r"\s+", " ", sentence.strip().lower())
        if len(normal) > 25:
            if normal in seen:
                duplicate = True
                break
            seen.add(normal)
    originality = 0.4 if duplicate else 1.0

    headline = str(version.get("headline") or "")
    sensational = "!" in headline or any(
        term in headline.lower() for term in SENSATIONAL_TERMS
    )
    letters = [ch for ch in text if ch.isalpha()]
    shouting = bool(letters) and sum(1 for ch in letters if ch.isupper()) / len(letters) > 0.3
    brand_fit = 0.5 if (sensational or shouting) else 1.0

    technical_codes = {
        finding.get("code")
        for finding in gate_results.get("technical", {}).get("findings", [])
    }
    limiting = {
        "missing_required_field",
        "invalid_metadata",
        "placeholder_content",
        "malformed_link",
        "exceeds_format_limit",
        "missing_slug",
    }
    if "missing_required_field" in technical_codes:
        format_compliance = 0.0
    elif technical_codes & limiting:
        format_compliance = 0.5
    else:
        format_compliance = 1.0

    risk_score = {"low": 1.0, "medium": 0.6, "high": 0.3, "blocked": 0.0}.get(
        risk_class, 0.0
    )

    return {
        "factual_support": round(factual_support, 4),
        "citation_accuracy": round(citation_accuracy, 4),
        "relevance": round(relevance, 4),
        "clarity": round(clarity, 4),
        "originality": round(originality, 4),
        "brand_fit": round(brand_fit, 4),
        "format_compliance": round(format_compliance, 4),
        "risk": round(risk_score, 4),
    }


# ---------------------------------------------------------------------------
# Versioned, calibrated policy
# ---------------------------------------------------------------------------


def _decode_policy(row: Any) -> dict[str, Any]:
    thresholds = _json_loads(row["thresholds_json"], {})
    if not isinstance(thresholds, dict):
        thresholds = {}
    clean: dict[str, float] = {}
    for metric in SCORE_METRICS:
        value = thresholds.get(metric, DEFAULT_THRESHOLDS[metric])
        try:
            clean[metric] = float(value)
        except (TypeError, ValueError):
            clean[metric] = float(DEFAULT_THRESHOLDS[metric])
    return {
        "version": str(row["version"]),
        "thresholds": clean,
        "calibration_samples": int(row["calibration_samples"] or 0),
        "calibrated_against": str(row["calibrated_against"] or ""),
        "active": bool(int(row["active"] or 0)),
        "created_at": str(row["created_at"] or ""),
        "created_by": str(row["created_by"] or ""),
    }


def register_policy(
    conn: sqlite3.Connection,
    version: str,
    thresholds: dict[str, Any] | None = None,
    *,
    calibration_samples: int,
    calibrated_against: str,
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Store a versioned threshold set. It must cite the reviewed samples it was calibrated on."""
    key = str(version or "").strip()
    if not key:
        raise QCError("a policy needs a version key")
    samples = int(calibration_samples or 0)
    if samples < 1:
        raise QCError(
            "thresholds must be calibrated against reviewed samples: calibration_samples >= 1"
        )
    basis = str(calibrated_against or "").strip()
    if not basis:
        raise QCError("say which reviewed samples the thresholds were calibrated against")
    merged = dict(DEFAULT_THRESHOLDS)
    for metric, value in (thresholds or {}).items():
        if metric not in SCORE_METRICS:
            raise QCError(f"unknown score metric {metric!r}")
        number = float(value)
        if number < 0 or number > 1:
            raise QCError(f"threshold for {metric} must be in [0, 1]")
        merged[metric] = number
    existing = conn.execute(
        "SELECT version FROM qc_policies WHERE version = ?", (key,)
    ).fetchone()
    if existing is not None:
        row = conn.execute(
            "SELECT * FROM qc_policies WHERE version = ?", (key,)
        ).fetchone()
        return _decode_policy(row)
    conn.execute("UPDATE qc_policies SET active = 0")
    conn.execute(
        """
        INSERT INTO qc_policies(
            version, thresholds_json, calibration_samples, calibrated_against, active,
            created_at, created_by
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            key,
            json.dumps(merged, sort_keys=True),
            samples,
            basis[:400],
            at or utc_now(),
            str(actor or "owner"),
        ),
    )
    conn.commit()
    audit.record(
        conn,
        "qc.policy.registered",
        actor=actor,
        entity_type="qc_policy",
        entity_id=key,
        detail={"samples": samples, "calibrated_against": basis[:200]},
    )
    row = conn.execute(
        "SELECT * FROM qc_policies WHERE version = ?", (key,)
    ).fetchone()
    return _decode_policy(row)


def active_policy(
    conn: sqlite3.Connection, *, version: str = ""
) -> dict[str, Any]:
    """The requested policy, or the active one, falling back to the built-in defaults."""
    if version:
        row = conn.execute(
            "SELECT * FROM qc_policies WHERE version = ?", (version,)
        ).fetchone()
        if row is None:
            raise QCError(f"no QC policy {version!r} is registered")
        return _decode_policy(row)
    row = conn.execute(
        "SELECT * FROM qc_policies WHERE active = 1 ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    if row is not None:
        return _decode_policy(row)
    return {
        "version": DEFAULT_POLICY_VERSION,
        "thresholds": dict(DEFAULT_THRESHOLDS),
        "calibration_samples": 0,
        "calibrated_against": "built-in defaults (not yet calibrated)",
        "active": False,
        "created_at": "",
        "created_by": "",
    }


# ---------------------------------------------------------------------------
# Running QC and reading stored runs
# ---------------------------------------------------------------------------


def _row_to_run(row: Any) -> dict[str, Any]:
    return {
        "qc_run_id": str(row["qc_run_id"]),
        "item_id": str(row["item_id"]),
        "version": int(row["version"] or 0),
        "format": str(row["format"] or ""),
        "platform": str(row["platform"] or ""),
        "policy_version": str(row["policy_version"] or ""),
        "risk_class": str(row["risk_class"] or "low"),
        "decision": str(row["decision"] or "human_review"),
        "hard_fail": bool(int(row["hard_fail"] or 0)),
        "requires_human_review": bool(int(row["requires_human_review"] or 0)),
        "autopilot_eligible": bool(int(row["autopilot_eligible"] or 0)),
        "risk_signals": _json_loads(row["risk_signals_json"], []),
        "reason": str(row["reason"] or ""),
        "content_digest": str(row["content_digest"] or ""),
        "model_calls": int(row["model_calls"] or 0),
        "created_at": str(row["created_at"] or ""),
        "created_by": str(row["created_by"] or ""),
        "finished_at": str(row["finished_at"] or ""),
    }


def gates_for(conn: sqlite3.Connection, qc_run_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM qc_gates WHERE qc_run_id = ? ORDER BY gate_id", (qc_run_id,)
    ).fetchall()
    order = {name: index for index, name in enumerate(GATES)}
    result = [
        {
            "gate": str(row["gate"]),
            "status": str(row["status"]),
            "hard_fail": bool(int(row["hard_fail"] or 0)),
            "checks_run": int(row["checks_run"] or 0),
            "findings": _json_loads(row["findings_json"], []),
            "checked_at": str(row["checked_at"] or ""),
        }
        for row in rows
    ]
    result.sort(key=lambda item: order.get(item["gate"], 99))
    return result


def scores_for(conn: sqlite3.Connection, qc_run_id: str) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM qc_scores WHERE qc_run_id = ?", (qc_run_id,)
    ).fetchall()
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        result[str(row["metric"])] = {
            "score": float(row["score"]),
            "threshold": float(row["threshold"]),
            "passed": bool(int(row["passed"] or 0)),
            "notes": str(row["notes"] or ""),
        }
    return result


def _hydrate_run(conn: sqlite3.Connection, row: Any) -> dict[str, Any]:
    run = _row_to_run(row)
    run["gates"] = gates_for(conn, run["qc_run_id"])
    run["scores"] = scores_for(conn, run["qc_run_id"])
    entry = conn.execute(
        "SELECT queue_id, status FROM review_queue WHERE qc_run_id = ?",
        (run["qc_run_id"],),
    ).fetchone()
    run["queue_id"] = str(entry["queue_id"]) if entry is not None else ""
    run["review_status"] = str(entry["status"]) if entry is not None else ""
    return run


def get_run(conn: sqlite3.Connection, qc_run_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM qc_runs WHERE qc_run_id = ?", (qc_run_id,)
    ).fetchone()
    if row is None:
        return None
    return _hydrate_run(conn, row)


def latest_run(
    conn: sqlite3.Connection, item_id: str, *, version: int | None = None
) -> dict[str, Any] | None:
    clauses = ["item_id = ?"]
    params: list[Any] = [item_id]
    if version is not None:
        clauses.append("version = ?")
        params.append(int(version))
    row = conn.execute(
        "SELECT * FROM qc_runs WHERE "
        + " AND ".join(clauses)
        + " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        params,
    ).fetchone()
    if row is None:
        return None
    return _hydrate_run(conn, row)


def run_qc(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    version: int | None = None,
    format: str = "",
    platform: str = "",
    actor: str = "qc",
    policy_version: str = "",
    risk_flags: list[str] | None = None,
    at: str = "",
) -> dict[str, Any]:
    """Run all five gates on one content version, persist the run and route it (§10).

    Deterministic and offline: no model call and no network call. Re-running on unchanged
    content with the same policy/format/platform and risk flags returns the stored run
    (``created`` False); a different flag set is a different check with its own run id.
    """
    store = ContentStore(conn)
    item = store.get(item_id)
    if item is None:
        raise QCError(f"no content item {item_id}")
    versions = store.versions(item_id)
    if not versions:
        raise QCError(f"content item {item_id} has no version to check")
    if version is None:
        current = store.current_version(item_id) or versions[-1]
        chosen = current
    else:
        matches = [row for row in versions if int(row["version"]) == int(version)]
        if not matches:
            raise QCError(f"content item {item_id} has no version {version}")
        chosen = matches[0]
    version_no = int(chosen["version"])

    ledger = EvidenceLedger(conn)
    claims = ledger.claims_for(item_id)
    links_by_claim = {
        str(claim["claim_id"]): ledger.links_for(str(claim["claim_id"]))
        for claim in claims
    }
    citations = {
        str(row["citation_id"]): row for row in ledger.citations_for_item(item_id)
    }

    flags = sorted(
        set(_normalise_flags(risk_flags))
        | _campaign_flags_for_item(conn, item_id),
        key=editorial_review.RISK_FLAGS.index,
    )
    fmt = str(format or "").strip().lower()
    plat = str(platform or "").strip().lower()

    gates = [
        gate_factual(chosen, claims, links_by_claim, citations),
        gate_citation(claims, links_by_claim, citations),
        gate_editorial(chosen, claims),
        gate_technical(chosen, item, format=fmt, platform=plat),
        gate_rights(chosen, claims, flags),
    ]
    gate_results = {gate["gate"]: gate for gate in gates}
    text = draft_text(chosen)
    risk_info = classify_risk(claims, flags, gate_results, text)
    risk_class = risk_info["risk_class"]

    policy = active_policy(conn, version=policy_version)
    thresholds = policy["thresholds"]
    raw_scores = _compute_scores(
        chosen,
        item,
        claims,
        links_by_claim,
        citations,
        gate_results,
        risk_class,
        format=fmt,
        platform=plat,
    )
    scores = {
        metric: {
            "score": float(raw_scores[metric]),
            "threshold": float(thresholds.get(metric, DEFAULT_THRESHOLDS[metric])),
            "passed": float(raw_scores[metric])
            >= float(thresholds.get(metric, DEFAULT_THRESHOLDS[metric])),
            "notes": "",
        }
        for metric in SCORE_METRICS
    }

    any_hard = any(gate["hard_fail"] for gate in gates)
    any_fail = any(gate["status"] == "fail" for gate in gates)
    failed_scores = [metric for metric, entry in scores.items() if not entry["passed"]]
    failed_gates = [gate["gate"] for gate in gates if gate["status"] == "fail"]

    # FR-040: hard failures override every numeric score; scores never average a gate away.
    if risk_class == "blocked" or any_hard:
        decision = "blocked"
    elif any_fail or risk_class in ("medium", "high") or failed_scores:
        decision = "human_review"
    else:
        decision = "pass"
    requires_human_review = decision != "pass"
    autopilot_eligible = decision == "pass" and risk_class == "low"

    parts: list[str] = []
    if decision == "blocked":
        parts.append("blocked")
    elif decision == "human_review":
        parts.append("human review required")
    else:
        parts.append("all five gates passed")
    if failed_gates:
        parts.append("failed gates: " + ", ".join(failed_gates))
    if any_hard:
        parts.append("hard failure present")
    if risk_class != "low":
        parts.append(f"risk class {risk_class}")
    if failed_scores and decision != "blocked":
        parts.append("below threshold: " + ", ".join(sorted(failed_scores)))
    reason = "; ".join(parts)

    digest = _content_digest(chosen)
    # Risk flags are part of the run identity: the same draft checked without a
    # synthetic-media flag must not satisfy a later check that names the flag, since the
    # rights gate and the risk class differ between the two.
    qc_run_id = deterministic_id(
        "qcr", item_id, version_no, digest, fmt, plat, policy["version"], "|".join(flags)
    )
    existing = conn.execute(
        "SELECT * FROM qc_runs WHERE qc_run_id = ?", (qc_run_id,)
    ).fetchone()
    if existing is not None:
        stored = _hydrate_run(conn, existing)
        stored["created"] = False
        return stored

    now = at or utc_now()
    conn.execute(
        """
        INSERT INTO qc_runs(
            qc_run_id, item_id, version, format, platform, policy_version, risk_class,
            decision, hard_fail, requires_human_review, autopilot_eligible,
            risk_signals_json, reason, content_digest, model_calls, created_at,
            created_by, finished_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
        """,
        (
            qc_run_id,
            item_id,
            version_no,
            fmt,
            plat,
            policy["version"],
            risk_class,
            decision,
            1 if (any_hard or risk_class == "blocked") else 0,
            1 if requires_human_review else 0,
            1 if autopilot_eligible else 0,
            json.dumps(risk_info["signals"], sort_keys=True),
            reason[:400],
            digest,
            now,
            str(actor or "qc"),
            now,
        ),
    )
    for gate in gates:
        conn.execute(
            """
            INSERT INTO qc_gates(
                qc_run_id, gate, status, hard_fail, checks_run, findings_json, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                qc_run_id,
                gate["gate"],
                gate["status"],
                1 if gate["hard_fail"] else 0,
                int(gate["checks_run"]),
                json.dumps(gate["findings"], ensure_ascii=False, sort_keys=True),
                now,
            ),
        )
    for metric in SCORE_METRICS:
        entry = scores[metric]
        conn.execute(
            """
            INSERT INTO qc_scores(qc_run_id, metric, score, threshold, passed, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                qc_run_id,
                metric,
                entry["score"],
                entry["threshold"],
                1 if entry["passed"] else 0,
                entry["notes"],
            ),
        )
    queue_id = ""
    if decision != "pass":
        queue_id = deterministic_id("rvq", qc_run_id, item_id)
        priority = {"blocked": 100, "high": 80, "medium": 50, "low": 30}.get(
            risk_class, 30
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO review_queue(
                queue_id, item_id, qc_run_id, risk_class, reason, priority, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?, ?)
            """,
            (queue_id, item_id, qc_run_id, risk_class, reason[:400], priority, now, now),
        )
    conn.commit()
    audit.record(
        conn,
        "qc.run.completed",
        actor=actor,
        entity_type="content_item",
        entity_id=item_id,
        detail={
            "qc_run_id": qc_run_id,
            "version": version_no,
            "decision": decision,
            "risk_class": risk_class,
            "hard_fail": bool(any_hard or risk_class == "blocked"),
            "failed_gates": failed_gates,
            "policy_version": policy["version"],
        },
    )
    if queue_id:
        audit.record(
            conn,
            "qc.review.queued",
            actor=actor,
            entity_type="content_item",
            entity_id=item_id,
            detail={"queue_id": queue_id, "qc_run_id": qc_run_id, "risk_class": risk_class},
        )
    stored = get_run(conn, qc_run_id) or {}
    stored["created"] = True
    return stored


# ---------------------------------------------------------------------------
# Human review queue
# ---------------------------------------------------------------------------


def _row_to_queue(row: Any) -> dict[str, Any]:
    return {
        "queue_id": str(row["queue_id"]),
        "item_id": str(row["item_id"]),
        "qc_run_id": str(row["qc_run_id"]),
        "risk_class": str(row["risk_class"]),
        "reason": str(row["reason"] or ""),
        "priority": int(row["priority"] or 0),
        "status": str(row["status"]),
        "claimed_by": str(row["claimed_by"] or ""),
        "claimed_at": str(row["claimed_at"] or ""),
        "resolved_by": str(row["resolved_by"] or ""),
        "resolved_at": str(row["resolved_at"] or ""),
        "resolution_note": str(row["resolution_note"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def review_queue(
    conn: sqlite3.Connection,
    *,
    status: str = "",
    item_id: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Queue entries, highest priority first."""
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        if status not in ("waiting", "claimed", "approved", "rejected", "cancelled"):
            raise QCError(f"unknown queue status {status!r}")
        clauses.append("status = ?")
        params.append(status)
    if item_id:
        clauses.append("item_id = ?")
        params.append(item_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit or 200), 500)))
    rows = conn.execute(
        "SELECT * FROM review_queue" + where
        + " ORDER BY priority DESC, created_at ASC, rowid ASC LIMIT ?",
        params,
    ).fetchall()
    return [_row_to_queue(row) for row in rows]


def claim_review(
    conn: sqlite3.Connection,
    queue_id: str,
    *,
    reviewer: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Move a waiting entry to ``claimed``. Double-claiming another reviewer's entry refuses."""
    row = conn.execute(
        "SELECT * FROM review_queue WHERE queue_id = ?", (queue_id,)
    ).fetchone()
    if row is None:
        raise QCError(f"no review queue entry {queue_id}")
    who = str(reviewer or "").strip()
    if not who:
        raise QCError("claiming a review needs a reviewer name")
    if str(row["status"]) != "waiting":
        raise QCError(f"review {queue_id} is {row['status']}, not waiting")
    now = at or utc_now()
    conn.execute(
        "UPDATE review_queue SET status = 'claimed', claimed_by = ?, claimed_at = ?,"
        " updated_at = ? WHERE queue_id = ?",
        (who[:60], now, now, queue_id),
    )
    conn.commit()
    audit.record(
        conn,
        "qc.review.claimed",
        actor=who,
        entity_type="review_queue",
        entity_id=queue_id,
        detail={"item_id": str(row["item_id"])},
    )
    updated = conn.execute(
        "SELECT * FROM review_queue WHERE queue_id = ?", (queue_id,)
    ).fetchone()
    return _row_to_queue(updated)


def resolve_review(
    conn: sqlite3.Connection,
    queue_id: str,
    decision: str,
    *,
    actor: str = "owner",
    note: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Record an owner decision (``approved`` or ``rejected``) on a queued draft."""
    verdict = str(decision or "").strip().lower()
    if verdict not in ("approved", "rejected"):
        raise QCError("a review decision is 'approved' or 'rejected'")
    row = conn.execute(
        "SELECT * FROM review_queue WHERE queue_id = ?", (queue_id,)
    ).fetchone()
    if row is None:
        raise QCError(f"no review queue entry {queue_id}")
    if str(row["status"]) not in ("waiting", "claimed"):
        raise QCError(f"review {queue_id} is already {row['status']}")
    who = str(actor or "").strip()
    if not who:
        raise QCError("resolving a review needs an actor")
    clean_note = str(note or "").strip()
    if len(clean_note) > 500:
        raise QCError("note is limited to 500 characters")
    if verdict == "rejected" and not clean_note:
        raise QCError("a rejection needs a note saying why")
    now = at or utc_now()
    conn.execute(
        "UPDATE review_queue SET status = ?, resolved_by = ?, resolved_at = ?,"
        " resolution_note = ?, updated_at = ? WHERE queue_id = ?",
        (verdict, who[:60], now, clean_note, now, queue_id),
    )
    conn.commit()
    audit.record(
        conn,
        "qc.review.resolved",
        actor=who,
        entity_type="review_queue",
        entity_id=queue_id,
        detail={
            "decision": verdict,
            "note": clean_note,
            "item_id": str(row["item_id"]),
            "qc_run_id": str(row["qc_run_id"]),
        },
    )
    updated = conn.execute(
        "SELECT * FROM review_queue WHERE queue_id = ?", (queue_id,)
    ).fetchone()
    return _row_to_queue(updated)


def review_decision(
    conn: sqlite3.Connection, qc_run_id: str
) -> dict[str, Any] | None:
    """The queue entry for a QC run, if it was ever queued."""
    row = conn.execute(
        "SELECT * FROM review_queue WHERE qc_run_id = ?", (qc_run_id,)
    ).fetchone()
    return _row_to_queue(row) if row is not None else None


def queue_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts per queue status and the highest-priority waiting entry."""
    counts = {status: 0 for status in ("waiting", "claimed", "approved", "rejected", "cancelled")}
    for row in conn.execute(
        "SELECT status, COUNT(*) AS n FROM review_queue GROUP BY status"
    ).fetchall():
        counts[str(row["status"])] = int(row["n"])
    waiting = review_queue(conn, status="waiting")
    return {
        "counts": counts,
        "waiting_total": counts["waiting"],
        "next": waiting[0] if waiting else None,
    }


# ---------------------------------------------------------------------------
# Publishing precheck — the one question a publishing path asks
# ---------------------------------------------------------------------------


def publish_precheck(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    platform: str = "",
    format: str = "",
    version: int | None = None,
) -> dict[str, Any]:
    """Can this content version leave the machine? Never raises; reports a stable code.

    Refuses when no QC run covers the version (``qc_required``), when the run is blocked
    (``qc_blocked``), and when the run routed to human review without an approved queue
    decision (``review_required`` / ``high_risk_review_required``). A high-risk draft can
    never bypass the review queue, whatever any score says.
    """
    result: dict[str, Any] = {
        "allowed": False,
        "code": "",
        "reason": "",
        "item_id": item_id,
        "version": 0,
        "qc_run_id": "",
        "risk_class": "",
        "decision": "",
        "queue_id": "",
        "review_status": "",
        "autopilot_eligible": False,
    }
    store = ContentStore(conn)
    item = store.get(item_id)
    if item is None:
        result.update(code="unknown_item", reason=f"no content item {item_id}")
        return result
    current = store.current_version(item_id)
    if current is None:
        result.update(code="no_content", reason=f"content item {item_id} has no version")
        return result
    version_no = int(current["version"]) if version is None else int(version)
    row = conn.execute(
        "SELECT * FROM qc_runs WHERE item_id = ? AND version = ?"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (item_id, version_no),
    ).fetchone()
    if row is None:
        result.update(
            version=version_no,
            code="qc_required",
            reason=f"no QC run covers version {version_no}; run QC before publishing",
        )
        return result
    run = _hydrate_run(conn, row)
    result.update(
        version=version_no,
        qc_run_id=run["qc_run_id"],
        risk_class=run["risk_class"],
        decision=run["decision"],
        autopilot_eligible=bool(run["autopilot_eligible"]),
        queue_id=run.get("queue_id", ""),
        review_status=run.get("review_status", ""),
    )
    if run["decision"] == "blocked":
        result.update(
            code="qc_blocked",
            reason=(
                "QC blocked this draft"
                + (f": {run['reason']}" if run.get("reason") else "")
                + "; remediate and re-run QC"
            ),
        )
        return result
    if run["decision"] == "human_review":
        status = str(run.get("review_status") or "")
        if status == "approved":
            result.update(
                allowed=True,
                code="review_approved",
                reason="the owner approved this draft in the human review queue",
            )
            return result
        high = run["risk_class"] == "high"
        result.update(
            code="high_risk_review_required" if high else "review_required",
            reason=(
                f"human review is mandatory for risk class {run['risk_class']}; "
                + (
                    "the queued review was rejected"
                    if status == "rejected"
                    else "no approved review decision is recorded"
                )
            ),
        )
        return result
    # decision == "pass"; a high or blocked class must still never bypass review.
    if run["risk_class"] in ("high", "blocked"):
        result.update(
            code="high_risk_review_required",
            reason="a high-risk draft cannot pass without an approved human review",
        )
        return result
    result.update(
        allowed=True,
        code="qc_pass",
        reason="all five gates passed and no risk class requires human review",
    )
    return result


def require_publishable(
    conn: sqlite3.Connection, item_id: str, **kwargs: Any
) -> dict[str, Any]:
    """:func:`publish_precheck`, raising :class:`QCPublishBlocked` when not allowed."""
    precheck = publish_precheck(conn, item_id, **kwargs)
    if not precheck["allowed"]:
        raise QCPublishBlocked(precheck["reason"], code=precheck["code"] or "qc_blocked")
    return precheck
