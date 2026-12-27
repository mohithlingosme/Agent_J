"""Deterministic retrieval and provenance evaluation (R3 exit gate, spec §6.5).

Runs a fixed corpus through the real ingestion and retrieval code — no network, no model —
and computes the measures spec §6.5 names: Recall@K, Precision@K, MRR, nDCG@K, citation
precision (every returned citation resolves to an exact stored passage), temporal
correctness (point-in-time version selection), jurisdiction correctness, tier compliance,
abstention when no evidence exists and claim validation (a verbatim claim is supported, a
fabricated quote is rejected).

The corpus is built in a temporary directory with an in-memory SQLite database, a raw
store under the temp dir and a scripted fetcher:

* a statute ingested twice (v1 in force 2020-01-01 … 2026-01-01, v2 from 2026-01-01) so a
  point-in-time query before and after the amendment selects different versions;
* a Supreme Court judgment (Tier A, IN), a legal-news report that repeats one judgment
  sentence verbatim (Tier B, IN — exercises dedup with ``also_found_in``), a vendor
  commentary (Tier C, GLOBAL) and a Singapore judgment (Tier A, SG) to exercise the
  jurisdiction and tier filters.

Re-running the same ingest exercises "unchanged ⇒ no model call" (an unchanged event must
be reported with zero model calls). Thresholds are floors, declared below; the evaluation
passes only when every metric meets its floor.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

from lexbrief.ingest import FetchResponse, ingest_url, list_versions
from lexbrief.retrieval import (
    ANSWER_POLICY,
    build_context,
    get_trace,
    validate_claims,
)
from lexbrief.source_registry import set_rights, sync_registry, upsert_source
from lexbrief.storage.schema import initialize_schema

__all__ = [
    "EVAL_K",
    "THRESHOLDS",
    "run_evaluation",
    "main",
]

EVAL_K = 4

#: Floors the gate must meet (spec §6.5). Declared before running; do not lower silently.
THRESHOLDS: dict[str, float] = {
    "recall_at_k": 0.95,
    "precision_at_k": 0.85,
    "mrr": 0.95,
    "ndcg_at_k": 0.95,
    "citation_exactness": 1.0,
    "temporal_correctness": 1.0,
    "jurisdiction_correctness": 1.0,
    "tier_compliance": 1.0,
    "no_source_abstain_rate": 1.0,
    "answer_coverage": 1.0,
    "claim_validation_accuracy": 1.0,
}

DEFAULT_NOW = "2026-12-17T09:00:00+00:00"

STATUTE_URL = "https://www.indiacode.nic.in/act/example-rights-act"
JUDGMENT_URL = "https://main.sci.gov.in/judgment/2026/101"
NEWS_URL = "https://www.livelaw.in/news/2026/kaveri-privacy-ruling"
VENDOR_URL = "https://openai.com/news/notes-on-model-governance"
SG_URL = "https://www.elitigation.sg/gd/2026/42"

STATUTE_V1 = (
    "EXPLANATORY NOTE\n\n"
    "This Act consolidates the example rights relating to liberty and privacy.\n\n"
    "Section 4. Personal liberty\n\n"
    "No person shall be deprived of personal liberty except according to the procedure "
    "established by law.\n\n"
    "Section 5. Privacy of communications\n\n"
    "Every citizen has the right to privacy in their communications.\n"
)

STATUTE_V2 = (
    "EXPLANATORY NOTE\n\n"
    "This Act consolidates the example rights relating to liberty and privacy, as amended.\n\n"
    "Section 4. Personal liberty\n\n"
    "No person shall be deprived of personal liberty except according to the procedure "
    "established by law.\n\n"
    "Section 5. Privacy of communications\n\n"
    "Every citizen has the right to privacy in their communications, subject to the "
    "Data Protection Board.\n\n"
    "The Data Protection Board may frame regulations for data fiduciaries.\n"
)

JUDGMENT_TEXT = (
    "Kaveri Data Trust v. Union of India\n\n"
    "JUDGMENT\n\n"
    "The Court holds that informational privacy is a facet of the right to personal "
    "liberty under Article 21 of the Constitution. Any processing of personal data by the "
    "State must answer to the test of proportionality.\n\n"
    "The matter is remitted to the High Court for fresh consideration.\n"
)

_SHARED_HOLDING = (
    "The Court holds that informational privacy is a facet of the right to personal "
    "liberty under Article 21 of the Constitution. Any processing of personal data by the "
    "State must answer to the test of proportionality."
)

NEWS_TEXT = (
    "Supreme Court affirms informational privacy in Kaveri Data Trust ruling\n\n"
    "The Supreme Court on Tuesday held that informational privacy is a facet of the right "
    "to personal liberty under Article 21 of the Constitution. Any processing of personal "
    "data by the State must answer to the test of proportionality.\n\n"
    + _SHARED_HOLDING
    + "\n\n"
    "The ruling in Kaveri Data Trust v. Union of India was delivered by a two-judge bench.\n"
)

VENDOR_TEXT = (
    "Notes on model governance\n\n"
    "Informational privacy is becoming a design constraint for language models. Teams "
    "should document training provenance carefully.\n"
)

SG_TEXT = (
    "Public Prosecutor v. Tan\n\n"
    "In this jurisdiction informational privacy has been read into Article 12 of the "
    "Constitution. The appeal is dismissed.\n"
)


class _ScriptedFetcher:
    """Fetches from a dict of scripted responses; records every call (no sockets)."""

    def __init__(self) -> None:
        self.responses: dict[str, dict[str, Any]] = {}
        self.calls: list[dict[str, Any]] = []

    def script(
        self,
        url: str,
        body: str | bytes = "",
        *,
        status: int = 200,
        content_type: str = "text/plain; charset=utf-8",
        headers: dict[str, str] | None = None,
        error: str = "",
    ) -> None:
        payload = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        merged = {"Content-Type": content_type}
        merged.update(headers or {})
        self.responses[url] = {
            "status": status,
            "body": payload,
            "headers": merged,
            "error": error,
        }

    def __call__(self, url: str, headers: dict[str, str]) -> FetchResponse:
        self.calls.append({"url": url, "headers": dict(headers)})
        item = self.responses.get(url)
        if item is None:
            return FetchResponse(status_code=404, error="not scripted")
        return FetchResponse(
            status_code=item["status"],
            body=item["body"],
            headers=item["headers"],
            error=item["error"],
        )


def _build_corpus(connection: sqlite3.Connection, raw_root: Path, fetcher: _ScriptedFetcher) -> dict[str, Any]:
    """Ingest the evaluation corpus through the real ingest pipeline."""
    sync_registry(connection, now=DEFAULT_NOW)
    set_rights(
        connection,
        "indiacode",
        "permitted",
        robots_status="allowed",
        retrieval_method="document",
        now=DEFAULT_NOW,
    )
    set_rights(
        connection,
        "supreme_court_india",
        "permitted",
        robots_status="allowed",
        retrieval_method="document",
        now=DEFAULT_NOW,
    )
    for source_id in ("livelaw", "openai"):
        set_rights(connection, source_id, "permitted", robots_status="allowed", now=DEFAULT_NOW)
    upsert_source(
        connection,
        "sg_court",
        name="Singapore Courts (evaluation fixture)",
        publisher="Supreme Court of Singapore",
        category="judiciary",
        base_url="https://www.elitigation.sg",
        streams="L",
        authority_tier="A",
        retrieval_method="html",
        primary_evidence=True,
        rights_status="permitted",
        robots_status="allowed",
        geography="SG",
        now=DEFAULT_NOW,
    )

    fetcher.script(STATUTE_URL, STATUTE_V1)
    fetcher.script(JUDGMENT_URL, JUDGMENT_TEXT)
    fetcher.script(NEWS_URL, NEWS_TEXT)
    fetcher.script(VENDOR_URL, VENDOR_TEXT)
    fetcher.script(SG_URL, SG_TEXT)

    outcomes: dict[str, Any] = {}
    outcomes["statute_v1"] = ingest_url(
        connection,
        source_id="indiacode",
        url=STATUTE_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T07:00:00+00:00",
        title="Example Rights Act, 2020",
        doc_type="statute",
        issuer="Parliament of India",
        jurisdiction="IN",
        language="en",
        effective_from="2020-01-01",
        effective_to="2026-01-01",
    )
    fetcher.script(STATUTE_URL, STATUTE_V2)
    outcomes["statute_v2"] = ingest_url(
        connection,
        source_id="indiacode",
        url=STATUTE_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T07:30:00+00:00",
        title="Example Rights Act, 2020",
        doc_type="statute",
        issuer="Parliament of India",
        jurisdiction="IN",
        language="en",
        effective_from="2026-01-01",
        effective_to="",
    )
    outcomes["judgment"] = ingest_url(
        connection,
        source_id="supreme_court_india",
        url=JUDGMENT_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:00:00+00:00",
        title="Kaveri Data Trust v. Union of India",
        doc_type="judgment",
        issuer="Supreme Court of India",
        jurisdiction="IN",
        language="en",
        published_at="2026-12-15",
    )
    outcomes["news"] = ingest_url(
        connection,
        source_id="livelaw",
        url=NEWS_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:05:00+00:00",
        title="Supreme Court affirms informational privacy in Kaveri Data Trust ruling",
        doc_type="news",
        issuer="Live Law",
        jurisdiction="IN",
        language="en",
        published_at="2026-12-16",
    )
    outcomes["vendor"] = ingest_url(
        connection,
        source_id="openai",
        url=VENDOR_URL,
        stream="T",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:10:00+00:00",
        title="Notes on model governance",
        doc_type="commentary",
        issuer="OpenAI",
        jurisdiction="GLOBAL",
        language="en",
        published_at="2026-12-14",
    )
    outcomes["sg"] = ingest_url(
        connection,
        source_id="sg_court",
        url=SG_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:15:00+00:00",
        title="Public Prosecutor v. Tan",
        doc_type="judgment",
        issuer="Supreme Court of Singapore",
        jurisdiction="SG",
        language="en",
        published_at="2026-12-10",
    )
    return outcomes


def _golden_cases(outcomes: dict[str, Any]) -> list[dict[str, Any]]:
    statute = outcomes["statute_v1"]["document_id"]
    judgment = outcomes["judgment"]["document_id"]
    news = outcomes["news"]["document_id"]
    vendor = outcomes["vendor"]["document_id"]
    sg = outcomes["sg"]["document_id"]
    return [
        {
            "id": "statute_phrase",
            "query": "procedure established by law",
            "expected_docs": [statute],
        },
        {
            "id": "topic_all_sources",
            "query": "informational privacy",
            "expected_docs": [judgment, news, vendor, sg],
        },
        {
            "id": "jurisdiction_filter",
            "query": "informational privacy",
            "jurisdiction": "IN",
            "expected_docs": [judgment, news],
        },
        {
            "id": "tier_a_only",
            "query": "informational privacy",
            "min_tier": "A",
            "expected_docs": [judgment, sg],
        },
        {
            "id": "tier_b_and_jurisdiction",
            "query": "informational privacy",
            "min_tier": "B",
            "jurisdiction": "IN",
            "expected_docs": [judgment, news],
        },
        {
            "id": "point_in_time_before_amendment",
            "query": "communications",
            "requested_date": "2024-06-01",
            "expected_docs": [statute],
            "expected_version_number": 1,
        },
        {
            "id": "point_in_time_after_amendment",
            "query": "communications",
            "requested_date": "2026-06-01",
            "expected_docs": [statute],
            "expected_version_number": 2,
        },
        {
            "id": "future_text_not_in_force",
            "query": "fiduciaries",
            "requested_date": "2024-06-01",
            "expected_docs": [],
            "expect_abstain": True,
        },
        {
            "id": "amended_text_in_force",
            "query": "fiduciaries",
            "requested_date": "2026-06-01",
            "expected_docs": [statute],
            "expected_version_number": 2,
        },
        {
            "id": "judgment_by_name",
            "query": "Kaveri",
            "expected_docs": [judgment, news],
        },
        {
            "id": "proportionality",
            "query": "proportionality",
            "expected_docs": [judgment, news],
        },
        {
            "id": "no_evidence",
            "query": "quantum entanglement patent royalty",
            "expected_docs": [],
            "expect_abstain": True,
        },
    ]


def _group_docs(result: dict[str, Any]) -> set[str]:
    docs = {str(result["document_id"])}
    for extra in result.get("also_found_in") or []:
        docs.add(str(extra.get("document_id", "")))
    return {doc for doc in docs if doc}


def _verify_citation(
    connection: sqlite3.Connection,
    raw_root: Path,
    result: dict[str, Any],
) -> bool:
    """Re-check a returned citation against the stored passage and raw bytes."""
    row = connection.execute(
        "SELECT p.*, v.raw_key, v.extraction_method,"
        "       v.char_count AS version_char_count, v.document_id AS v_doc"
        "  FROM passages p JOIN document_versions v ON v.version_id = p.version_id"
        " WHERE p.passage_id = ?",
        (result["passage_id"],),
    ).fetchone()
    if row is None:
        return False
    if row["document_id"] != result["document_id"] or row["version_id"] != result["version_id"]:
        return False
    if row["text_sha256"] != result["text_sha256"]:
        return False
    stored_text = str(row["text"])
    if result["text"] and not stored_text.startswith(result["text"]):
        return False
    import hashlib

    if hashlib.sha256(stored_text.encode("utf-8")).hexdigest() != row["text_sha256"]:
        return False
    if row["char_end"] - row["char_start"] != row["char_count"]:
        return False
    if row["char_start"] < 0 or row["char_end"] > int(row["version_char_count"]):
        return False
    if row["extraction_method"] == "plain" and row["raw_key"]:
        raw_path = raw_root / str(row["raw_key"])
        if raw_path.exists():
            from lexbrief.passages import normalize_text, verify_passage

            raw_text = normalize_text(raw_path.read_bytes().decode("utf-8", errors="replace"))
            if not verify_passage(raw_text, dict(row)):
                return False
    return bool(result.get("citation"))


def _metric_round(value: float) -> float:
    return round(float(value), 4)


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the full deterministic evaluation and return the evidence dict."""
    with tempfile.TemporaryDirectory(prefix="lexbrief-r3-eval-") as tmp:
        raw_root = Path(tmp) / "raw"
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        initialize_schema(connection)
        try:
            return _run(connection, raw_root, write_evidence)
        finally:
            connection.close()


def _run(
    connection: sqlite3.Connection,
    raw_root: Path,
    write_evidence: str | Path | None,
) -> dict[str, Any]:
    fetcher = _ScriptedFetcher()
    outcomes = _build_corpus(connection, raw_root, fetcher)

    model_calls = sum(int(outcome.get("model_calls", 0)) for outcome in outcomes.values())

    # Unchanged re-ingest: same bytes → unchanged, no new version, no model call.
    unchanged_events = 0
    reingest = ingest_url(
        connection,
        source_id="supreme_court_india",
        url=JUDGMENT_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:30:00+00:00",
    )
    if reingest["status"] == "unchanged":
        unchanged_events += 1
    # 304 Not Modified with the stored ETag present in the conditional headers.
    fetcher.script(JUDGMENT_URL, b"", status=304, headers={"ETag": '"e1"'})
    fetcher.responses[JUDGMENT_URL]["headers"].pop("Content-Type", None)
    not_modified = ingest_url(
        connection,
        source_id="supreme_court_india",
        url=JUDGMENT_URL,
        stream="L",
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:40:00+00:00",
    )
    if not_modified["status"] == "unchanged" and not_modified["http_status"] == 304:
        unchanged_events += 1

    cases = _golden_cases(outcomes)
    case_results: list[dict[str, Any]] = []
    recalls: list[float] = []
    precisions: list[float] = []
    ndcgs: list[float] = []
    reciprocal_ranks: list[float] = []
    temporal_pass = 0
    temporal_total = 0
    abstain_pass = 0
    abstain_total = 0
    covered = 0
    answerable = 0
    citation_total = 0
    citation_ok = 0
    jurisdiction_total = 0
    jurisdiction_ok = 0
    tier_total = 0
    tier_ok = 0
    traces_expected = 0
    import math

    for case in cases:
        bundle = build_context(
            connection,
            case["query"],
            requested_date=case.get("requested_date"),
            jurisdiction=case.get("jurisdiction"),
            min_tier=case.get("min_tier"),
            k=EVAL_K,
            now="2026-12-17T09:00:00+00:00",
        )
        traces_expected += 1
        expected = set(case["expected_docs"])
        results = bundle["results"]
        returned_docs: set[str] = set()
        relevant_flags: list[bool] = []
        for result in results:
            docs = _group_docs(result)
            returned_docs |= docs
            relevant_flags.append(bool(docs & expected))
            citation_total += 1
            if _verify_citation(connection, raw_root, result):
                citation_ok += 1
            if case.get("jurisdiction"):
                jurisdiction_total += 1
                if str(result.get("jurisdiction", "")).lower() == str(
                    case["jurisdiction"]
                ).lower():
                    jurisdiction_ok += 1
            tier_total += 1
            allowed = {"A": 0, "B": 1, "C": 2}.get(
                str(case.get("min_tier") or "C").upper(), 2
            )
            rank = {"A": 0, "B": 1, "C": 2}.get(str(result.get("authority_tier")), 2)
            if rank <= allowed:
                tier_ok += 1

        if expected:
            answerable += 1
            recall = len(expected & returned_docs) / len(expected)
            precision = (
                len(expected & returned_docs) / len(returned_docs)
                if returned_docs
                else 0.0
            )
            dcg = 0.0
            for index, flag in enumerate(relevant_flags):
                if flag:
                    dcg += 1.0 / math.log2(index + 2)
            idcg = 0.0
            ideal = min(sum(1 for flag in relevant_flags if flag), EVAL_K)
            for index in range(ideal):
                idcg += 1.0 / math.log2(index + 2)
            ndcg = (dcg / idcg) if idcg > 0 else 0.0
            rr = 0.0
            for index, flag in enumerate(relevant_flags):
                if flag:
                    rr = 1.0 / (index + 1)
                    break
            recalls.append(recall)
            precisions.append(precision)
            ndcgs.append(ndcg)
            reciprocal_ranks.append(rr)
            if not bundle["abstain"]:
                covered += 1
        else:
            abstain_total += 1
            if bundle["abstain"] and bundle["result_count"] == 0:
                abstain_pass += 1

        if case.get("requested_date"):
            temporal_total += 1
            case_ok = True
            if case.get("expect_abstain"):
                case_ok = bool(bundle["abstain"] and bundle["result_count"] == 0)
            else:
                if not results:
                    case_ok = False
                else:
                    top = results[0]
                    if case.get("expected_version_number") is not None:
                        case_ok = case_ok and (
                            int(top["version_number"]) == int(case["expected_version_number"])
                        )
                    for result in results:
                        start = str(result.get("effective_from") or "")
                        end = str(result.get("effective_to") or "")
                        date = str(case["requested_date"])
                        if start and start > date:
                            case_ok = False
                        if end and end < date:
                            case_ok = False
            if case_ok:
                temporal_pass += 1

        case_results.append(
            {
                "id": case["id"],
                "query": case["query"],
                "filters": {
                    "jurisdiction": case.get("jurisdiction"),
                    "min_tier": case.get("min_tier"),
                    "requested_date": case.get("requested_date"),
                },
                "abstain": bool(bundle["abstain"]),
                "result_count": bundle["result_count"],
                "expected_docs": sorted(expected),
                "returned_docs": sorted(returned_docs),
                "relevant_groups": sum(1 for flag in relevant_flags if flag),
                "trace_id": bundle["trace_id"],
            }
        )

    def _mean(values: list[float]) -> float:
        return sum(values) / len(values) if values else 1.0

    metrics = {
        "recall_at_k": _metric_round(_mean(recalls)),
        "precision_at_k": _metric_round(_mean(precisions)),
        "mrr": _metric_round(_mean(reciprocal_ranks)),
        "ndcg_at_k": _metric_round(_mean(ndcgs)),
        "citation_exactness": _metric_round(
            citation_ok / citation_total if citation_total else 1.0
        ),
        "temporal_correctness": _metric_round(
            temporal_pass / temporal_total if temporal_total else 1.0
        ),
        "jurisdiction_correctness": _metric_round(
            jurisdiction_ok / jurisdiction_total if jurisdiction_total else 1.0
        ),
        "tier_compliance": _metric_round(tier_ok / tier_total if tier_total else 1.0),
        "no_source_abstain_rate": _metric_round(
            abstain_pass / abstain_total if abstain_total else 1.0
        ),
        "answer_coverage": _metric_round(covered / answerable if answerable else 1.0),
    }

    # --- Claim validation: a verbatim quote is supported, a fabricated one is rejected. ---
    topic_bundle = build_context(
        connection,
        "informational privacy",
        jurisdiction="IN",
        k=EVAL_K,
        now="2026-12-17T09:00:00+00:00",
    )
    traces_expected += 1
    top_result = topic_bundle["results"][0] if topic_bundle["results"] else None
    claims: list[dict[str, Any]] = []
    expectations: list[bool] = []
    if top_result is not None:
        verbatim = str(top_result["text"])[10:80]
        claims.append(
            {
                "claim": "Verbatim holding quoted from the top passage",
                "passage_ids": [top_result["passage_id"]],
                "quote": verbatim,
                "trace_id": topic_bundle["trace_id"],
            }
        )
        expectations.append(True)
        claims.append(
            {
                "claim": "Fabricated quote attributed to the top passage",
                "passage_ids": [top_result["passage_id"]],
                "quote": "Quantum royalties are payable on every patent.",
            }
        )
        expectations.append(False)
        claims.append(
            {
                "claim": "Claim with no passage reference",
                "passage_ids": [],
            }
        )
        expectations.append(False)
        claims.append(
            {
                "claim": "Unknown passage id",
                "passage_ids": ["psg_does_not_exist"],
            }
        )
        expectations.append(False)
    validation = validate_claims(connection, claims)
    correct = 0
    for item, expected_flag in zip(validation["claims"], expectations):
        if bool(item["supported"]) == bool(expected_flag):
            correct += 1
    claim_accuracy = _metric_round(correct / len(expectations) if expectations else 1.0)

    # --- Corpus counts and provenance of the trace rows. ---
    corpus = {
        "sources": int(connection.execute("SELECT COUNT(*) FROM source_registry").fetchone()[0]),
        "documents": int(connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0]),
        "versions": int(
            connection.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0]
        ),
        "passages": int(connection.execute("SELECT COUNT(*) FROM passages").fetchone()[0]),
        "traces": int(
            connection.execute("SELECT COUNT(*) FROM retrieval_traces").fetchone()[0]
        ),
        "fetcher_calls": len(fetcher.calls),
        "model_calls": model_calls,
        "unchanged_events": unchanged_events,
        "audit_document_events": int(
            connection.execute(
                "SELECT COUNT(*) FROM audit_logs WHERE action LIKE 'document.%'"
            ).fetchone()[0]
        ),
    }
    trace_rows_ok = corpus["traces"] == traces_expected
    last_trace = get_trace(connection, topic_bundle["trace_id"])
    trace_roundtrip = bool(last_trace and last_trace["result_ids"])

    metrics["claim_validation_accuracy"] = claim_accuracy
    failed = [
        name
        for name, floor in THRESHOLDS.items()
        if float(metrics.get(name, 0.0)) < float(floor)
    ]
    checks = {
        "unchanged_no_model_calls": unchanged_events == 2 and model_calls == 0,
        "trace_per_search": trace_rows_ok,
        "trace_roundtrip": trace_roundtrip,
        "dedup_preserved_sources": any(
            result.get("also_found_in") for result in topic_bundle["results"]
        ),
        "abstain_sets_policy": (
            bool(topic_bundle["answer_policy"])
            and topic_bundle["answer_policy"] == ANSWER_POLICY
        ),
        "statute_two_versions": len(
            list_versions(connection, outcomes["statute_v1"]["document_id"])
        )
        == 2,
    }
    result: dict[str, Any] = {
        "generated_at": DEFAULT_NOW,
        "evaluation": "retrieval_and_provenance",
        "k": EVAL_K,
        "metrics": metrics,
        "thresholds": THRESHOLDS,
        "failed_metrics": failed,
        "checks": checks,
        "passed": (not failed) and all(checks.values()),
        "corpus": corpus,
        "cases": case_results,
        "claim_validation": {
            "checked": validation["checked"],
            "supported": validation["supported"],
            "unsupported": validation["unsupported"],
            "unsupported_rate": validation["unsupported_rate"],
        },
        "model_calls": model_calls,
        "network_calls": 0,
        "answer_policy": ANSWER_POLICY,
    }
    if write_evidence is not None:
        path = Path(write_evidence)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic retrieval and provenance evaluation (spec §6.5)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r3-eval] retrieval and provenance evaluation")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:28s} {value:8.4f} (floor {floor}) {mark}")
        for name, value in sorted(result["checks"].items()):
            print(f"  check {name:26s} {'ok' if value else 'FAIL'}")
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
