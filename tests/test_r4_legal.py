"""R4: legal intelligence — dates, lifecycle events, judgments, versions and diffs.

Every test uses an in-memory database and scripted fetch responses; no test opens
a network connection or the live database.
"""

from __future__ import annotations

import pytest

from lexbrief import ingest, legal, legal_brief, watchlists
from lexbrief import source_registry as sr
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

JUDGMENT_TEXT = """Supreme Court of India
Kaveri v Union of India
Civil Appeal No. 123 of 2026
[2026] 5 SCC 123
Coram: Justice A. Rao, Justice B. Nair
Date of decision: 12 December 2026
Upload date: 15 December 2026

The appellant challenged the order of the High Court of Bombay.

Section 12 of the Data Protection Act, 2023 was considered.

We hold that an appeal does not automatically stay a judgment.

The appeal is dismissed.
"""

HIGH_COURT_TEXT = """High Court of Delhi
Kaveri Power Ltd v State
W.P. (C) No. 456 of 2026
Coram: Justice C. Menon
Date of decision: 10 December 2026

We hold that the petitioner is entitled to a hearing.

The petition is dismissed.
"""

ACT_V1_TEXT = """The Sample Regulation Act, 2026
Received the assent of the President on 1 November 2026.
Published in the Gazette of India on 5 November 2026.

1. Short title
This Act may be called the Sample Regulation Act, 2026.

2. Definitions
Board means the Sample Board.

3. Penalty
Whoever contravenes section 2 shall be liable to a penalty.
"""

ACT_V2_TEXT = """The Sample Regulation Act, 2026
Notification dated 1 December 2026.
In exercise of its powers, the Central Government directs that section 2 shall come into force on 1 January 2027.

1. Short title
This Act may be called the Sample Regulation Act, 2026.

2. Definitions
Board means the Sample Regulatory Board.

4. Appeals
An appeal shall lie to the Appellate Authority.
"""

BILL_V1_TEXT = """The Sample Governance Bill, 2026
A Bill to provide for governance.
Introduced in the Lok Sabha on 2 December 2026.
Passed by the Lok Sabha on 10 December 2026.

1. Short title
This Bill may be called the Sample Governance Bill, 2026.
"""

BILL_V2_TEXT = """The Sample Governance Bill, 2026
A Bill to provide for governance.
Introduced in the Lok Sabha on 2 December 2026.
Passed by the Lok Sabha on 10 December 2026.
Passed by the Rajya Sabha on 16 December 2026.

1. Short title
This Bill may be called the Sample Governance Bill, 2026.
"""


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


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_parse_date_accepts_iso_and_english_forms_and_rejects_impossible_dates() -> None:
    assert legal.parse_date("2026-12-15") == "2026-12-15"
    assert legal.parse_date("12 December 2026") == "2026-12-12"
    assert legal.parse_date("1st November 2026") == "2026-11-01"
    assert legal.parse_date("December 12, 2026") == "2026-12-12"
    assert legal.parse_date("31 February 2026") is None
    assert legal.parse_date("not a date") is None
    assert legal.parse_date("") is None


def test_extract_dates_keeps_assent_gazette_and_commencement_separate() -> None:
    text = (
        "Received the assent of the President on 1 November 2026.\n"
        "Published in the Gazette of India on 5 November 2026.\n"
        "It shall come into force on 1 April 2027.\n"
    )
    rows = {row["date_kind"]: row["date_value"] for row in legal.extract_dates_from_text(text)}
    assert rows["assent"] == "2026-11-01"
    assert rows["gazette_publication"] == "2026-11-05"
    assert rows["commencement"] == "2027-04-01"


def test_validate_transition_covers_houses_judgments_and_refusals() -> None:
    valid, after, _ = legal.validate_transition("UNKNOWN", "BILL_INTRODUCED", instrument_type="bill")
    assert valid is True and after == "BILL_INTRODUCED"

    valid, after, _ = legal.validate_transition(
        "HOUSE_PASSED",
        "HOUSE_PASSED",
        instrument_type="bill",
        house="Rajya Sabha",
        prior_houses=("Lok Sabha",),
    )
    assert valid is True and after == "REQUIRED_HOUSES_PASSED"

    valid, after, _ = legal.validate_transition(
        "HOUSE_PASSED",
        "HOUSE_PASSED",
        instrument_type="bill",
        house="Lok Sabha",
        prior_houses=("Lok Sabha",),
    )
    assert valid is False and after == "HOUSE_PASSED"

    valid, after, _ = legal.validate_transition(
        "WITHDRAWN", "ASSENT_RECEIVED", instrument_type="bill"
    )
    assert valid is False and after == "WITHDRAWN"

    valid, after, _ = legal.validate_transition(
        "UNKNOWN", "JUDGMENT_DELIVERED", instrument_type="judgment"
    )
    assert valid is True and after == "JUDGMENT_DELIVERED"

    with pytest.raises(ValueError):
        legal.validate_transition("UNKNOWN", "NOT_AN_EVENT", instrument_type="act")


def test_classify_diff_class_is_deterministic() -> None:
    assert legal.classify_diff_class("2", "Definitions", "", "Board means X.") == "insertion"
    assert legal.classify_diff_class("3", "Penalty", "Old text.", "") == "omission"
    assert (
        legal.classify_diff_class("2", "Definitions", "Board means A.", "Board means B.")
        == "definition_change"
    )
    assert (
        legal.classify_diff_class("5", "Appeals", "An appeal lies.", "An appeal shall lie.")
        == "substitution"
    )
    assert (
        legal.classify_diff_class("2", "Definitions", "a", "b", explicit="definition_change")
        == "definition_change"
    )


# ---------------------------------------------------------------------------
# Judgments
# ---------------------------------------------------------------------------


def test_process_judgment_extracts_fields_and_persists_court_metadata(store) -> None:
    conn = store["conn"]
    out = _ingest(
        store,
        "supreme_court_india",
        "https://sci.example/kaveri",
        JUDGMENT_TEXT,
        "2026-12-16T08:00:00+00:00",
        stream="L",
        title="Kaveri v Union of India",
        doc_type="judgment",
        jurisdiction="IN",
    )
    result = legal.process_legal_instrument(
        conn, out["document_id"], upload_date="2026-12-15", now="2026-12-16T08:01:00+00:00"
    )
    assert result["instrument_type"] == "judgment"
    assert result["model_calls"] == 0
    assert result["verification_status"] == "VERIFIED"

    judgment = result["judgment"]
    assert judgment["court"] == "Supreme Court of India"
    assert int(judgment["bench_strength"]) == 2
    assert judgment["judges"] == ["Justice A. Rao", "Justice B. Nair"]
    assert "Civil Appeal No. 123 of 2026" in str(judgment["case_number"])
    assert judgment["citation"] == "[2026] 5 SCC 123"
    assert judgment["decision_date"] == "2026-12-12"

    instrument = legal.get_instrument(conn, result["instrument_id"])
    assert instrument["court"] == "Supreme Court of India"
    assert instrument["bench_strength"] == 2
    assert instrument["case_number"] == judgment["case_number"]
    assert instrument["citation"] == "[2026] 5 SCC 123"
    assert instrument["judges"] == ["Justice A. Rao", "Justice B. Nair"]
    assert instrument["lifecycle_state"] == "JUDGMENT_DELIVERED"

    significance = result["significance"]
    assert significance["binds_nationwide"] is True

    dates = {row["date_kind"]: row["date_value"] for row in result["dates"]}
    assert dates["decision"] == "2026-12-12"
    assert dates["upload"] == "2026-12-15"


def test_high_court_judgment_is_not_nationwide_binding(store) -> None:
    conn = store["conn"]
    out = _ingest(
        store,
        "ecourts",
        "https://ecourts.example/kaveri-power",
        HIGH_COURT_TEXT,
        "2026-12-16T08:30:00+00:00",
        stream="L",
        title="Kaveri Power Ltd v State",
        doc_type="judgment",
        jurisdiction="IN",
    )
    result = legal.process_legal_instrument(
        conn, out["document_id"], now="2026-12-16T08:31:00+00:00"
    )
    assert result["instrument_type"] == "judgment"
    assert result["judgment"]["court"] == "High Court of Delhi"
    assert result["significance"]["binds_nationwide"] is False
    assert result["significance"]["authority"] == "high_court"


def test_reprocessing_the_same_judgment_is_idempotent(store) -> None:
    conn = store["conn"]
    out = _ingest(
        store,
        "supreme_court_india",
        "https://sci.example/kaveri",
        JUDGMENT_TEXT,
        "2026-12-16T08:00:00+00:00",
        stream="L",
        title="Kaveri v Union of India",
        doc_type="judgment",
        jurisdiction="IN",
    )
    first = legal.process_legal_instrument(
        conn, out["document_id"], upload_date="2026-12-15", now="2026-12-16T08:01:00+00:00"
    )
    second = legal.process_legal_instrument(
        conn, out["document_id"], upload_date="2026-12-15", now="2026-12-16T08:05:00+00:00"
    )
    assert second["instrument_id"] == first["instrument_id"]
    assert second["new_events"] == 0
    assert second["alerts"] == []
    # Nothing material changed, so no second brief is built.
    assert second["brief"] is None
    briefs = legal_brief.list_legal_briefs(
        conn, instrument_id=first["instrument_id"]
    )
    assert [item["brief_id"] for item in briefs] == [first["brief"]["brief_id"]]
    counts = conn.execute(
        "SELECT COUNT(*) FROM legal_lifecycle_events WHERE instrument_id = ?",
        (first["instrument_id"],),
    ).fetchone()[0]
    first_event_count = len(first["events"])
    assert counts == first_event_count


def test_record_treatment_rejects_unknown_treatment(store) -> None:
    conn = store["conn"]
    instrument = legal.register_instrument(
        conn,
        instrument_type="judgment",
        title="Kaveri v Union of India",
        court="Supreme Court of India",
        now="2026-12-16T08:00:00+00:00",
    )
    with pytest.raises(ValueError):
        legal.record_treatment(
            conn, instrument["instrument_id"], treatment="DOUBTED"
        )


# ---------------------------------------------------------------------------
# Legislation: versions, diffs, alerts
# ---------------------------------------------------------------------------


def test_act_two_versions_produce_diffs_and_critical_update_alerts(store) -> None:
    conn = store["conn"]
    watchlists.create_watchlist(
        conn,
        name="Legislation watch",
        keywords=["Sample Regulation Act"],
        jurisdictions=["IN"],
        min_priority="Informational",
        now="2026-12-16T08:55:00+00:00",
    )
    v1_out = _ingest(
        store,
        "egazette",
        "https://egazette.example/sample-act",
        ACT_V1_TEXT,
        "2026-12-16T09:00:00+00:00",
        stream="L",
        title="The Sample Regulation Act, 2026",
        doc_type="statute",
        jurisdiction="IN",
    )
    v1 = legal.process_legal_instrument(conn, v1_out["document_id"], now="2026-12-16T09:01:00+00:00")
    assert v1["instrument_type"] == "act"
    assert v1["version"]["version_number"] == 1
    assert v1["version"]["label"] == "original"
    assert get_state(conn, v1["instrument_id"]) == "GAZETTE_PUBLISHED"
    dates = {(row["date_kind"], row["section_ref"]): row["date_value"] for row in v1["dates"]}
    assert dates[("assent", "")] == "2026-11-01"
    assert dates[("gazette_publication", "")] == "2026-11-05"
    assert len(v1["alerts"]) == 2
    assert all(a["kind"] == "new" and a["priority"] == "Normal" for a in v1["alerts"])
    v1_alert_ids = {a["alert_id"] for a in v1["alerts"]}

    v2_out = _ingest(
        store,
        "egazette",
        "https://egazette.example/sample-act",
        ACT_V2_TEXT,
        "2026-12-16T10:00:00+00:00",
        stream="L",
        title="The Sample Regulation Act, 2026",
        doc_type="statute",
        jurisdiction="IN",
    )
    v2 = legal.process_legal_instrument(conn, v2_out["document_id"], now="2026-12-16T10:01:00+00:00")
    assert v2["instrument_id"] == v1["instrument_id"]
    assert v2["version"]["version_number"] == 2
    assert v2["version"]["label"] == "amendment"
    assert get_state(conn, v2["instrument_id"]) == "PARTIALLY_IN_FORCE"

    diffs = {d["section_ref"]: d for d in v2["diffs"]}
    assert set(diffs) == {"2", "3", "4"}
    assert diffs["2"]["diff_class"] == "definition_change"
    assert "Sample Board" in diffs["2"]["old_text"]
    assert "Sample Regulatory Board" in diffs["2"]["new_text"]
    assert diffs["3"]["diff_class"] == "omission"
    assert diffs["4"]["diff_class"] == "insertion"

    v2_dates = {(row["date_kind"], row["section_ref"]): row["date_value"] for row in v2["dates"]}
    assert v2_dates[("section_commencement", "2")] == "2027-01-01"

    assert len(v2["alerts"]) == 2
    assert all(
        a["priority"] == "Critical"
        and a["kind"] == "update"
        and a["update_of"] in v1_alert_ids
        for a in v2["alerts"]
    )


def test_bill_progresses_through_two_houses_and_refuses_a_duplicate(store) -> None:
    conn = store["conn"]
    v1_out = _ingest(
        store,
        "sansad",
        "https://sansad.example/governance-bill",
        BILL_V1_TEXT,
        "2026-12-16T11:00:00+00:00",
        stream="L",
        title="The Sample Governance Bill, 2026",
        doc_type="bill",
        jurisdiction="IN",
    )
    v1 = legal.process_legal_instrument(conn, v1_out["document_id"], now="2026-12-16T11:01:00+00:00")
    assert v1["instrument_type"] == "bill"
    assert get_state(conn, v1["instrument_id"]) == "HOUSE_PASSED"

    v2_out = _ingest(
        store,
        "sansad",
        "https://sansad.example/governance-bill",
        BILL_V2_TEXT,
        "2026-12-16T12:00:00+00:00",
        stream="L",
        title="The Sample Governance Bill, 2026",
        doc_type="bill",
        jurisdiction="IN",
    )
    v2 = legal.process_legal_instrument(conn, v2_out["document_id"], now="2026-12-16T12:01:00+00:00")
    assert v2["instrument_id"] == v1["instrument_id"]
    assert get_state(conn, v2["instrument_id"]) == "REQUIRED_HOUSES_PASSED"

    # A third identical processing must not invent a new event or alter state.
    again = legal.process_legal_instrument(conn, v2_out["document_id"], now="2026-12-16T12:05:00+00:00")
    assert again["new_events"] == 0
    assert get_state(conn, again["instrument_id"]) == "REQUIRED_HOUSES_PASSED"


def get_state(conn, instrument_id: str) -> str:
    instrument = legal.get_instrument(conn, instrument_id)
    assert instrument is not None
    return str(instrument["lifecycle_state"])
