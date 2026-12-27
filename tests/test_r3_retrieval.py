"""R3: hybrid passage retrieval, provenance enforcement and claim validation.

The corpus is built in a temporary database from scripted fetch responses; no test
opens a network connection or the live database.
"""

from __future__ import annotations

import pytest

from lexbrief import ingest, retrieval
from lexbrief import source_registry as sr
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

SHARED = (
    "The right to informational privacy includes proportionality of state action and "
    "procedural safeguards in every case."
)
V1_TEXT = (
    "Article 21\n\n"
    "No person shall be deprived of life except according to procedure established by law."
    "\n\n"
    "12. Definitions\n\n"
    "Communications data means messages carried by networks."
)
V2_TEXT = (
    "Article 21\n\n"
    "No person shall be deprived of life except according to procedure established by law."
    "\n\n"
    "12. Definitions\n\n"
    "Data fiduciaries shall protect communications data of every user."
)
JUDGMENT_TEXT = f"Article 21\n\n{SHARED}\n\nJudgment text on privacy."
NEWS_TEXT = f"{SHARED}\n\nToday the court heard the matter."
VENDOR_TEXT = "Our informational privacy update explains data handling for enterprise customers."
PACKING_TEXT = "packingprobe " + ("This sentence pads the passage for the packing probe. " * 8)


class ScriptedFetcher:
    def __init__(self) -> None:
        self.responses: list[ingest.FetchResponse] = []

    def script(self, body: str, content_type: str = "text/plain; charset=utf-8") -> "ScriptedFetcher":
        self.responses.append(
            ingest.FetchResponse(
                status_code=200,
                body=body.encode("utf-8"),
                headers={"Content-Type": content_type},
                error="",
            )
        )
        return self

    def __call__(self, url: str, headers: dict[str, str]) -> ingest.FetchResponse:
        return self.responses.pop(0)


@pytest.fixture()
def store(monkeypatch, tmp_path):
    data_root = tmp_path / "data"
    data_root.mkdir()
    raw_root = data_root / "raw"
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(raw_root))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data_root / "lexbrief.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(data_root / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(data_root / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(data_root / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(data_root / "social"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(data_root / "media"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(data_root / "admin"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(data_root / "backups"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        from lexbrief.storage.schema import initialize_schema

        initialize_schema(connection)
        yield {"conn": connection, "raw_root": raw_root}
    finally:
        connection.close()


def _ingest(store, source_id, url, body, now, *, method="document", **kwargs):
    conn = store["conn"]
    sr.ensure_source(conn, source_id)
    sr.set_rights(
        conn, source_id, "permitted", robots_status="allowed", retrieval_method=method
    )
    fetcher = ScriptedFetcher().script(body)
    outcome = ingest.ingest_url(
        conn,
        source_id=source_id,
        url=url,
        fetcher=fetcher,
        raw_root=store["raw_root"],
        now=now,
        **kwargs,
    )
    assert outcome["status"] in ("new", "changed"), outcome
    return outcome


@pytest.fixture()
def corpus(store):
    _ingest(
        store,
        "indiacode",
        "https://indiacode.example/statute",
        V1_TEXT,
        "2026-12-17T07:00:00+00:00",
        stream="L",
        title="Sample Statute",
        doc_type="statute",
        issuer="Ministry of Law",
        jurisdiction="IN",
        effective_from="2020-01-01",
        effective_to="2026-01-01",
    )
    _ingest(
        store,
        "indiacode",
        "https://indiacode.example/statute",
        V2_TEXT,
        "2026-12-17T07:30:00+00:00",
        stream="L",
        title="Sample Statute",
        doc_type="statute",
        issuer="Ministry of Law",
        jurisdiction="IN",
        effective_from="2026-01-01",
        effective_to="",
    )
    store["judgment"] = _ingest(
        store,
        "supreme_court_india",
        "https://sci.example/judgment",
        JUDGMENT_TEXT,
        "2026-12-17T08:00:00+00:00",
        stream="L",
        title="Kaveri v Union",
        doc_type="judgment",
        jurisdiction="IN",
    )
    store["news"] = _ingest(
        store,
        "livelaw",
        "https://livelaw.example/report",
        NEWS_TEXT,
        "2026-12-17T08:05:00+00:00",
        method="html",
        stream="L",
        title="Privacy report",
        doc_type="article",
        jurisdiction="IN",
    )
    store["vendor"] = _ingest(
        store,
        "openai",
        "https://openai.example/blog",
        VENDOR_TEXT,
        "2026-12-17T08:10:00+00:00",
        method="html",
        stream="T",
        title="Vendor note",
        doc_type="article",
        jurisdiction="US",
    )
    store["packing"] = _ingest(
        store,
        "egazette",
        "https://egazette.example/notice",
        PACKING_TEXT,
        "2026-12-17T08:15:00+00:00",
        stream="L",
        title="Packing notice",
        doc_type="notice",
        jurisdiction="IN",
    )
    return store


def test_results_carry_verifiable_citations_and_score_breakdowns(corpus) -> None:
    conn = corpus["conn"]
    bundle = retrieval.build_context(conn, "procedure established by law")
    assert bundle["abstain"] is False
    assert bundle["evidence_sufficient"] is True
    assert bundle["insufficient_reason"] == ""
    assert bundle["answer_policy"]
    assert bundle["result_count"] == len(bundle["results"]) >= 1
    top = bundle["results"][0]
    assert top["source_id"] == "indiacode"
    assert "procedure established by law" in top["text"].lower()
    assert top["authority_tier"] == "A"
    assert top["primary_evidence"] is True
    assert top["score"] > 0
    breakdown = top["score_breakdown"]
    for key in ("lexical", "semantic", "authority", "temporal", "exactness", "bm25"):
        assert key in breakdown
    assert breakdown["semantic"] == 0.0
    assert breakdown["exactness"] == 1.0
    assert breakdown["temporal"] == 0.5
    assert top["citation"].startswith(top["source_name"])
    assert "chars " in top["citation"]
    assert "sha256:" in top["citation"]
    assert top["char_start"] < top["char_end"]
    assert top["version_number"] == 2
    assert top["stream"] == "L"
    assert top["canonical_url"] == "https://indiacode.example/statute"

    # The returned snippet is an exact slice of the stored passage.
    row = conn.execute(
        "SELECT text FROM passages WHERE passage_id = ?", (top["passage_id"],)
    ).fetchone()
    assert top["text"] == row["text"]
    assert len(top["text"]) == top["char_count"]


def test_point_in_time_retrieval_uses_the_version_in_force(corpus) -> None:
    conn = corpus["conn"]
    before = retrieval.build_context(
        conn, "fiduciaries", requested_date="2024-06-01"
    )
    assert before["abstain"] is True
    assert before["results"] == []
    assert "no passage matched" in before["insufficient_reason"]

    after = retrieval.build_context(
        conn, "fiduciaries", requested_date="2026-06-01"
    )
    assert after["abstain"] is False
    assert after["results"][0]["version_number"] == 2
    assert "fiduciaries" in after["results"][0]["text"].lower()
    assert after["results"][0]["score_breakdown"]["temporal"] == 1.0
    for result in after["results"]:
        assert result["effective_from"] <= "2026-06-01"
        assert result["effective_to"] in ("",) or result["effective_to"] >= "2026-06-01"

    older = retrieval.build_context(
        conn, "procedure established by law", requested_date="2024-06-01"
    )
    newer = retrieval.build_context(
        conn, "procedure established by law", requested_date="2026-06-01"
    )
    assert older["results"][0]["version_number"] == 1
    assert newer["results"][0]["version_number"] == 2


def test_hard_filters_exclude_ineligible_sources_before_scoring(corpus) -> None:
    conn = corpus["conn"]

    indian = retrieval.build_context(conn, "informational privacy", jurisdiction="IN")
    assert indian["results"]
    assert all(item["jurisdiction"] == "IN" for item in indian["results"])
    assert all(item["source_id"] != "openai" for item in indian["results"])

    american = retrieval.build_context(conn, "informational privacy", jurisdiction="US")
    assert [item["source_id"] for item in american["results"]] == ["openai"]

    tier_a = retrieval.build_context(
        conn, "informational privacy", jurisdiction="IN", min_tier="A"
    )
    assert tier_a["results"]
    assert all(item["authority_tier"] == "A" for item in tier_a["results"])
    assert all(item["source_id"] != "livelaw" for item in tier_a["results"])

    stream_t = retrieval.build_context(conn, "informational privacy", stream="T")
    assert stream_t["results"]
    assert all(item["stream"] == "T" for item in stream_t["results"])

    statutes = retrieval.build_context(conn, "procedure established by law", doc_type="statute")
    assert statutes["results"]
    assert all(item["doc_type"] == "statute" for item in statutes["results"])

    single = retrieval.build_context(conn, "informational privacy", source_id="livelaw")
    assert single["results"]
    assert all(item["source_id"] == "livelaw" for item in single["results"])

    empty = retrieval.build_context(conn, "informational privacy", allowed_sources=[])
    assert empty["abstain"] is True
    assert empty["results"] == []

    allowed = retrieval.build_context(
        conn, "informational privacy", allowed_sources=["openai"]
    )
    assert allowed["results"]
    assert all(item["source_id"] == "openai" for item in allowed["results"])


def test_no_evidence_query_abstains_with_the_answer_policy(corpus) -> None:
    bundle = retrieval.build_context(corpus["conn"], "quantum entanglement patent royalty")
    assert bundle["abstain"] is True
    assert bundle["evidence_sufficient"] is False
    assert bundle["results"] == []
    assert bundle["result_count"] == 0
    assert bundle["insufficient_reason"] == (
        "no passage matched the query under the applied hard filters"
    )
    assert bundle["answer_policy"] == retrieval.ANSWER_POLICY
    assert "insufficient" in bundle["answer_policy"].lower()


def test_identical_passages_are_merged_and_name_every_source(corpus) -> None:
    conn = corpus["conn"]
    bundle = retrieval.build_context(conn, "proportionality of state action")
    shared = [item for item in bundle["results"] if item["text"] == SHARED]
    assert len(shared) == 1
    merged = shared[0]
    assert merged["also_found_in"]
    other_sources = {item["source_id"] for item in merged["also_found_in"]}
    assert merged["source_id"] in ("supreme_court_india", "livelaw")
    assert other_sources == {"supreme_court_india", "livelaw"} - {merged["source_id"]}
    for item in merged["also_found_in"]:
        assert item["passage_id"] and item["document_id"] and item["version_id"]
        assert item["score"] >= 0


def test_traces_are_stored_and_round_trip(corpus) -> None:
    conn = corpus["conn"]
    before = len(retrieval.latest_traces(conn, limit=50))
    bundle = retrieval.build_context(
        conn, "informational privacy", jurisdiction="IN", k=3,
        now="2026-12-17T09:00:00+00:00",
    )
    assert bundle["trace_id"].startswith("rtv_")
    assert bundle["filters"]["jurisdiction"] == "IN"
    assert bundle["filters"]["k"] == 3
    assert bundle["filters"]["requested_date"] is None
    assert bundle["created_at"] == "2026-12-17T09:00:00+00:00"

    trace = retrieval.get_trace(conn, bundle["trace_id"])
    assert trace is not None
    assert trace["query"] == "informational privacy"
    assert trace["result_ids"] == [item["passage_id"] for item in bundle["results"]]
    assert trace["result_count"] == bundle["result_count"]
    assert trace["filters"]["jurisdiction"] == "IN"
    assert trace["semantic"] is False
    assert retrieval.get_trace(conn, "rtv_missing") is None

    latest = retrieval.latest_traces(conn, limit=50)
    assert len(latest) == before + 1
    assert latest[0]["trace_id"] == bundle["trace_id"]

    untraced = retrieval.build_context(conn, "procedure established by law", trace=False)
    assert untraced["trace_id"].startswith("rtv_")
    assert len(retrieval.latest_traces(conn, limit=50)) == before + 1

    explicit = retrieval.build_context(
        conn, "procedure established by law", trace_id="rtv_fixed_0001"
    )
    assert explicit["trace_id"] == "rtv_fixed_0001"
    assert retrieval.get_trace(conn, "rtv_fixed_0001")["query"] == "procedure established by law"


def test_injected_embedder_enables_the_semantic_channel(corpus) -> None:
    conn = corpus["conn"]
    calls: list[int] = []

    def embed(texts: list[str]) -> list[list[float]]:
        calls.append(len(texts))
        return [[1.0, 0.0] if "privacy" in text.lower() else [0.0, 1.0] for text in texts]

    bundle = retrieval.build_context(
        conn, "informational privacy", jurisdiction="IN", embedder=embed
    )
    assert calls
    assert bundle["semantic"] is True
    assert bundle["results"]
    assert any(item["score_breakdown"]["semantic"] > 0 for item in bundle["results"])
    trace = retrieval.get_trace(conn, bundle["trace_id"])
    assert trace["semantic"] is True

    plain = retrieval.build_context(conn, "informational privacy", jurisdiction="IN")
    assert plain["semantic"] is False
    assert all(item["score_breakdown"]["semantic"] == 0.0 for item in plain["results"])


def test_context_packing_truncates_to_the_budget(corpus) -> None:
    conn = corpus["conn"]
    bundle = retrieval.build_context(conn, "packingprobe", max_chars=200)
    assert bundle["result_count"] == 1
    assert bundle["max_context_chars"] == 200
    assert bundle["context_chars"] <= 200
    assert bundle["context_truncated"] is True
    result = bundle["results"][0]
    assert result["truncated"] is True
    assert len(result["text"]) <= 200
    assert result["text"].startswith("packingprobe")
    assert result["char_count"] > result["text"].__len__()


def test_fts_index_can_be_synced_and_rebuilt(corpus) -> None:
    conn = corpus["conn"]
    assert retrieval.fts_available(conn) is False
    total = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
    assert retrieval.rebuild_fts(conn) == total
    assert retrieval.fts_available(conn) is True
    assert retrieval.sync_fts(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM passage_fts").fetchone()[0] == total


def test_validate_claims_requires_real_passages_and_verbatim_quotes(corpus) -> None:
    conn = corpus["conn"]
    bundle = retrieval.build_context(
        conn, "proportionality of state action", jurisdiction="IN"
    )
    pid = bundle["results"][0]["passage_id"]
    trace_id = bundle["trace_id"]
    vendor = retrieval.build_context(
        conn, "informational privacy", allowed_sources=["openai"]
    )
    vendor_pid = vendor["results"][0]["passage_id"]

    report = retrieval.validate_claims(
        conn,
        [
            {
                "claim": "Proportionality is part of informational privacy.",
                "passage_ids": [pid],
                "quote": "proportionality of state action",
                "trace_id": trace_id,
            },
            {
                "claim": "Quantum entanglement drives patent royalties.",
                "passage_ids": [pid],
                "quote": "quantum entanglement drives patent royalties",
            },
            {"claim": "A claim with no passage.", "passage_ids": []},
            {"claim": "A claim on a made-up passage.", "passage_ids": ["psg_does_not_exist"]},
            {
                "claim": "A passage outside the cited trace.",
                "passage_ids": [vendor_pid],
                "trace_id": trace_id,
            },
        ],
    )
    assert report["checked"] == 5
    assert report["supported"] == 1
    assert len(report["unsupported"]) == 4
    assert report["unsupported_rate"] == 0.8
    assert report["valid"] is False
    assert report["claims"][0]["supported"] is True
    assert "quote not found" in " ".join(report["claims"][1]["reasons"])
    assert "no passage referenced" in " ".join(report["claims"][2]["reasons"])
    assert "unknown passage" in " ".join(report["claims"][3]["reasons"])
    assert "was not returned by trace" in " ".join(report["claims"][4]["reasons"])

    clean = retrieval.validate_claims(
        conn,
        [
            {
                "claim": "Proportionality is part of informational privacy.",
                "passage_ids": [pid],
                "quote": "proportionality",
            }
        ],
    )
    # A single word from the quote is present; the claim validates cleanly.
    assert clean["valid"] is True
    assert clean["unsupported"] == []
    assert clean["unsupported_rate"] == 0.0


def test_cli_exit_code_reflects_abstention(corpus, capsys) -> None:
    assert (
        retrieval.main(
            ["--query", "procedure established by law", "--jurisdiction", "IN", "--json"]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert '"abstain": false' in printed or '"abstain":false' in printed
    assert retrieval.main(["--query", "quantum entanglement patent royalty", "--json"]) == 3
