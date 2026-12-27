"""R3: conditional fetch, immutable document versions and passage storage (FR-010..017).

Every fetcher is scripted in-process; no test opens a network connection or the live
database.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lexbrief import ingest, passages
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

NOW = "2026-12-17T09:00:00+00:00"
LATER = "2026-12-17T12:00:00+00:00"
URL = "https://www.livelaw.example/act-update"


class ScriptedFetcher:
    """Feeds queued responses and records every request's URL and headers."""

    def __init__(self) -> None:
        self.responses: list[ingest.FetchResponse] = []
        self.calls: list[dict] = []

    def script(
        self,
        body: bytes | str = b"",
        *,
        status: int = 200,
        content_type: str = "text/plain; charset=utf-8",
        headers: dict[str, str] | None = None,
        error: str = "",
    ) -> "ScriptedFetcher":
        merged = dict(headers or {})
        if content_type:
            merged.setdefault("Content-Type", content_type)
        payload = body.encode("utf-8") if isinstance(body, str) else body
        self.responses.append(
            ingest.FetchResponse(
                status_code=status, body=payload, headers=merged, error=error
            )
        )
        return self

    def __call__(self, url: str, headers: dict[str, str]) -> ingest.FetchResponse:
        self.calls.append({"url": url, "headers": dict(headers or {})})
        if not self.responses:
            raise AssertionError("the scripted fetcher received an unplanned request")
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
        yield {"conn": connection, "settings": settings, "raw_root": raw_root}
    finally:
        connection.close()


def _actions(conn) -> list[str]:
    return [
        str(row[0])
        for row in conn.execute("SELECT action FROM audit_logs ORDER BY seq").fetchall()
    ]


def _prepare(store, source_id="livelaw", rights="permitted"):
    from lexbrief import source_registry as sr

    sr.ensure_source(store["conn"], source_id)
    if rights:
        sr.set_rights(
            store["conn"],
            source_id,
            rights,
            robots_status="allowed",
            retrieval_method="html",
        )


def test_manual_only_source_is_blocked_before_any_fetch(store) -> None:
    conn = store["conn"]
    _prepare(store, "indiacode", rights=None)
    fetcher = ScriptedFetcher().script("should never be fetched")
    first = ingest.ingest_url(
        conn, source_id="indiacode", url="https://indiacode.example/x",
        fetcher=fetcher, raw_root=store["raw_root"], now=NOW,
    )
    assert first["status"] == "blocked"
    assert first["fetch_performed"] is False
    assert first["model_calls"] == 0
    assert first["rights_status"] == "manual_only"
    assert fetcher.calls == []
    assert _actions(conn).count("ingest.blocked") == 1

    second = ingest.ingest_url(
        conn, source_id="indiacode", url="https://indiacode.example/x",
        fetcher=fetcher, raw_root=store["raw_root"], now=NOW,
    )
    assert second["status"] == "blocked"
    assert _actions(conn).count("ingest.blocked") == 1


def test_restricted_rights_blocks_fetching_but_permitted_unlocks_it(store) -> None:
    conn = store["conn"]
    _prepare(store, "livelaw", rights="restricted")
    fetcher = ScriptedFetcher().script("blocked body")
    blocked = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert blocked["status"] == "blocked"
    assert blocked["fetch_performed"] is False
    assert fetcher.calls == []

    from lexbrief import source_registry as sr

    sr.set_rights(conn, "livelaw", "permitted", robots_status="allowed")
    allowed_fetcher = ScriptedFetcher().script("Permitted body text.")
    allowed = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=allowed_fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert allowed["status"] == "new"
    assert allowed["fetch_performed"] is True
    assert len(allowed_fetcher.calls) == 1


def test_new_document_stores_write_once_raw_version_passages_and_audit(store) -> None:
    conn = store["conn"]
    _prepare(store)
    body = (
        "THE SAMPLE ACT, 2026\n\n"
        "12. Definitions\n\n"
        "In this Act, Board means the Board."
    )
    fetcher = ScriptedFetcher().script(
        body,
        headers={"ETag": '"v1"', "Last-Modified": "Mon, 01 Dec 2026 00:00:00 GMT"},
    )
    outcome = ingest.ingest_url(
        conn,
        source_id="livelaw",
        url=URL,
        stream="L",
        fetcher=fetcher,
        raw_root=store["raw_root"],
        now=NOW,
        title="Sample Act",
        effective_from="2026-01-01",
        effective_to="",
    )
    assert outcome["status"] == "new"
    assert outcome["fetch_performed"] is True
    assert outcome["model_calls"] == 0
    assert outcome["http_status"] == 200
    assert outcome["version_number"] == 1
    assert outcome["extraction_method"] == "plain"
    assert outcome["extraction_confidence"] == 1.0
    assert outcome["passages"] >= 2
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert outcome["sha256"] == sha
    assert outcome["document_id"].startswith("doc_")
    assert outcome["version_id"].startswith("ver_")
    assert outcome["next_check_at"] != ""
    assert outcome["consecutive_failures"] == 0

    raw_path = Path(store["raw_root"]) / "docs" / sha[:2] / f"{sha}.bin"
    assert raw_path.read_bytes() == body.encode("utf-8")

    document = ingest.get_document(conn, outcome["document_id"])
    assert document["status"] == "active"
    assert document["version_count"] == 1
    assert document["current_version_id"] == outcome["version_id"]
    assert document["stream"] == "L"
    assert document["title"] == "Sample Act"

    versions = ingest.list_versions(conn, outcome["document_id"])
    assert len(versions) == 1
    version = versions[0]
    assert version["version_number"] == 1
    assert version["status"] == "active"
    assert version["change_reason"] == "new"
    assert version["sha256"] == sha
    assert version["raw_key"] == f"docs/{sha[:2]}/{sha}.bin"
    assert version["etag"] == '"v1"'
    assert version["char_count"] == len(passages.normalize_text(body))
    assert version["passage_count"] == outcome["passages"]
    assert version["retrieved_at"] == NOW

    stored = ingest.list_passages(conn, outcome["version_id"])
    assert len(stored) == outcome["passages"]
    for row in stored:
        assert passages.verify_passage(body, row) is True
        assert row["passage_id"].startswith("psg_")

    state = ingest.fetch_state_for(conn, "livelaw", URL)
    assert state["last_status"] == "new"
    assert state["etag"] == '"v1"'
    assert state["content_sha256"] == sha
    assert state["document_id"] == outcome["document_id"]
    assert state["request_count"] == 1
    assert state["detail"] == {}
    assert _actions(conn).count("document.new") == 1


def test_conditional_headers_are_sent_and_304_is_unchanged_without_a_new_version(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script(
        "First body paragraph.", headers={"ETag": '"e1"'}
    )
    first = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert first["status"] == "new"

    fetcher.script(b"", status=304, content_type="")
    second = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=LATER,
    )
    assert second["status"] == "unchanged"
    assert second["http_status"] == 304
    assert second["fetch_performed"] is True
    assert second["model_calls"] == 0
    assert fetcher.calls[-1]["headers"].get("If-None-Match") == '"e1"'
    assert len(ingest.list_versions(conn, first["document_id"])) == 1
    state = ingest.fetch_state_for(conn, "livelaw", URL)
    assert state["last_status"] == "unchanged"
    assert state["request_count"] == 2
    assert state["consecutive_failures"] == 0
    assert state["last_checked_at"] == LATER
    assert _actions(conn).count("document.new") == 1


def test_identical_bytes_without_304_are_also_unchanged(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script("Stable body text.")
    first = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    fetcher.script("Stable body text.")
    second = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=LATER,
    )
    assert first["status"] == "new"
    assert second["status"] == "unchanged"
    assert second["http_status"] == 200
    assert second["document_id"] == first["document_id"]
    assert len(ingest.list_versions(conn, first["document_id"])) == 1
    assert _actions(conn).count("document.changed") == 0


def test_changed_content_supersedes_the_previous_version_keeping_its_passages(store) -> None:
    conn = store["conn"]
    _prepare(store)
    v1_body = "12. Definitions\n\nIn this Act, Board means the old Board."
    fetcher = ScriptedFetcher().script(v1_body, headers={"ETag": '"one"'})
    first = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    v2_body = (
        "12. Definitions\n\nIn this Act, Board means the Data Protection Board.\n\n"
        "13. Fiduciaries\n\nData fiduciaries shall comply with this Act."
    )
    fetcher.script(v2_body, headers={"ETag": '"two"'})
    second = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=LATER, effective_from="2026-06-01",
    )
    assert second["status"] == "changed"
    assert second["version_number"] == 2
    assert second["document_id"] == first["document_id"]
    assert second["version_id"] != first["version_id"]
    assert second["next_check_at"] != ""

    versions = ingest.list_versions(conn, first["document_id"])
    assert [v["version_number"] for v in versions] == [1, 2]
    by_number = {v["version_number"]: v for v in versions}
    assert by_number[1]["status"] == "superseded"
    assert by_number[2]["status"] == "active"
    assert by_number[2]["change_reason"] == "changed"
    assert by_number[1]["effective_from"] == ""
    assert by_number[2]["effective_from"] == "2026-06-01"
    # Version 1 passages are untouched and still verify against the v1 bytes.
    v1_passages = ingest.list_passages(conn, first["version_id"])
    assert len(v1_passages) == first["passages"]
    for row in v1_passages:
        assert passages.verify_passage(v1_body, row) is True
    v2_passages = ingest.list_passages(conn, second["version_id"])
    assert len(v2_passages) == second["passages"]
    for row in v2_passages:
        assert passages.verify_passage(v2_body, row) is True
    document = ingest.get_document(conn, first["document_id"])
    assert document["version_count"] == 2
    assert document["current_version_id"] == second["version_id"]
    assert _actions(conn).count("document.changed") == 1
    # Both raw bodies keep their own write-once files.
    for body in (v1_body, v2_body):
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        assert (Path(store["raw_root"]) / "docs" / sha[:2] / f"{sha}.bin").exists()


def test_transport_errors_and_5xx_are_inaccessible_with_backoff_and_one_audit(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script(
        b"", status=0, content_type="", error="connection refused"
    )
    first = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert first["status"] == "inaccessible"
    assert first["fetch_performed"] is True
    assert first["model_calls"] == 0
    assert first["consecutive_failures"] == 1
    assert first["next_check_at"] > NOW
    assert first["reason"]
    assert _actions(conn).count("ingest.inaccessible") == 1

    fetcher.script(b"oops", status=503)
    second = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=LATER,
    )
    assert second["status"] == "inaccessible"
    assert second["http_status"] == 503
    assert second["consecutive_failures"] == 2
    assert second["next_check_at"] > LATER
    assert _actions(conn).count("ingest.inaccessible") == 1
    assert ingest.list_documents(conn, source_id="livelaw") == []

    state = ingest.fetch_state_for(conn, "livelaw", URL)
    assert state["last_status"] == "inaccessible"
    assert state["consecutive_failures"] == 2
    assert state["request_count"] == 2


def test_backoff_doubles_from_the_polling_interval_and_is_capped() -> None:
    assert ingest.backoff_seconds(3600, 1) == 3600
    assert ingest.backoff_seconds(3600, 2) == 7200
    assert ingest.backoff_seconds(3600, 3) == 14400
    assert ingest.backoff_seconds(10, 1) == 60
    assert ingest.backoff_seconds(3600, 40) == 604800


def test_conditional_headers_only_include_present_values() -> None:
    assert ingest.conditional_headers("", "") == {}
    assert ingest.conditional_headers('"e"', "") == {"If-None-Match": '"e"'}
    assert ingest.conditional_headers("", "Mon") == {"If-Modified-Since": "Mon"}
    assert ingest.conditional_headers('"e"', "Mon") == {
        "If-None-Match": '"e"',
        "If-Modified-Since": "Mon",
    }


def test_binary_pdf_is_manual_required_and_stores_no_document(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script(
        b"%PDF-1.4 binary payload", content_type="application/pdf"
    )
    outcome = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert outcome["status"] == "manual_required"
    assert outcome["fetch_performed"] is True
    assert outcome["model_calls"] == 0
    assert outcome["document_id"] == ""
    assert outcome["extraction_method"].startswith("unsupported")
    assert outcome["extraction_confidence"] == 0.0
    assert ingest.list_documents(conn) == []
    state = ingest.fetch_state_for(conn, "livelaw", URL)
    assert state["last_status"] == "manual_required"
    assert state["detail"]["content_type"] == "application/pdf"
    assert state["detail"]["raw_key"].startswith("docs/")
    raw_path = Path(store["raw_root"]) / state["detail"]["raw_key"]
    assert raw_path.read_bytes() == b"%PDF-1.4 binary payload"


def test_html_content_is_extracted_without_script_or_style_noise(store) -> None:
    conn = store["conn"]
    _prepare(store)
    html = (
        "<html><head><title>T</title><style>.x{color:red}</style>"
        "<script>var secret = 1;</script></head><body>"
        "<h1>THE SAMPLE ACT</h1><p>First paragraph of the Act.</p>"
        "<p>Second paragraph of the Act.</p></body></html>"
    )
    fetcher = ScriptedFetcher().script(html, content_type="text/html; charset=utf-8")
    outcome = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert outcome["status"] == "new"
    assert outcome["extraction_method"] == "html_text"
    assert outcome["extraction_confidence"] == 0.75
    stored = ingest.list_passages(conn, outcome["version_id"])
    joined = "\n".join(row["text"] for row in stored)
    assert "First paragraph of the Act." in joined
    assert "Second paragraph of the Act." in joined
    assert "color:red" not in joined
    assert "var secret" not in joined


def test_due_entries_follow_next_check_at(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script("Due check body.")
    outcome = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    assert outcome["next_check_at"] > NOW
    assert ingest.due_entries(conn, now=NOW) == []
    due = ingest.due_entries(conn, now="2027-01-01T00:00:00+00:00")
    assert [row["url"] for row in due] == [URL]
    assert due[0]["source_id"] == "livelaw"


def test_document_status_changes_are_validated_and_audited(store) -> None:
    conn = store["conn"]
    _prepare(store)
    fetcher = ScriptedFetcher().script("Status body text.")
    outcome = ingest.ingest_url(
        conn, source_id="livelaw", url=URL, fetcher=fetcher,
        raw_root=store["raw_root"], now=NOW,
    )
    with pytest.raises(ValueError):
        ingest.set_document_status(conn, outcome["document_id"], "deleted", now=LATER)
    with pytest.raises(LookupError):
        ingest.set_document_status(conn, "doc_missing", "withdrawn", now=LATER)

    ingest.set_document_status(
        conn, outcome["document_id"], "withdrawn", reason="corrected by court", now=LATER
    )
    document = ingest.get_document(conn, outcome["document_id"])
    assert document["status"] == "withdrawn"
    assert _actions(conn).count("document.status") == 1
    detail = json.loads(
        conn.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'document.status'"
        ).fetchone()[0]
    )
    assert detail.get("reason") == "corrected by court"
