"""Schema v2 migration plus the review and Markdown export workflow."""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief.pipeline_cli import main
from lexbrief.storage.repo import Repository, connect
from lexbrief.storage.schema import initialize_schema

NOW = "2026-11-07T12:00:00+00:00"
LATER = "2026-11-07T13:00:00+00:00"


def _set_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))


def _record(article_id: str = "a1", published_at: str = "2026-11-07T11:00:00+00:00", source: str = "barandbench") -> dict:
    return {
        "article_id": article_id,
        "source": source,
        "domain": "law",
        "url": f"https://example.test/{article_id}",
        "canonical_url": f"https://example.test/{article_id}",
        "title": "Court holds founder liable",
        "author": "",
        "published_at": published_at,
        "summary": "",
        "cleaned_text": "The court held the founder liable for fraudulent trading.",
        "content_hash": f"hash-{article_id}",
        "content_chars": 60,
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _brief(event_id: str = "evt_1", *, status: str = "ok", source_count: int = 0) -> dict:
    return {
        "brief_id": f"brf_{event_id}",
        "event_id": event_id,
        "model": "deepseek-r1:latest",
        "prompt_version": "extract-v3+brief-v3",
        "status": status,
        "headline": "Court holds founder liable for fraudulent trading",
        "lead": "A court held the founder liable.",
        "what_happened": "The judgment followed a long investigation.",
        "body": (
            "A court held the founder liable.\n\n"
            "The judgment followed a long investigation.\n\n"
            "The ruling changes how the group is wound up."
        ),
        "why_it_matters": "The ruling changes how the group is wound up.",
        "key_points": ["Liability established", "Final award pending"],
        "caveats": ["The final award is pending."],
        "word_count": 22,
        "source_count": source_count,
        "context": {"summary": "x"},
        "raw_output": "{}",
        "error": "boom" if status == "error" else "",
        "created_at": NOW,
        "updated_at": NOW,
    }


def _seed(repo: Repository) -> None:
    repo.insert_article(_record())
    repo.create_event(
        event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW
    )
    repo.attach_article(
        event_id="evt_1", article=_record(), similarity=1.0, now=NOW
    )
    assert repo.upsert_brief(_brief()) is True


def test_initialize_schema_migrates_a_v1_briefs_table():
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE briefs (
            brief_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            model TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            status TEXT NOT NULL,
            headline TEXT NOT NULL DEFAULT '',
            lead TEXT NOT NULL DEFAULT '',
            body TEXT NOT NULL DEFAULT '',
            why_it_matters TEXT NOT NULL DEFAULT '',
            key_points_json TEXT NOT NULL DEFAULT '[]',
            caveats_json TEXT NOT NULL DEFAULT '[]',
            word_count INTEGER NOT NULL DEFAULT 0,
            context_json TEXT NOT NULL DEFAULT '{}',
            raw_output TEXT NOT NULL DEFAULT '',
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    connection.execute("INSERT INTO meta VALUES('schema_version', '1')")
    connection.execute(
        """
        INSERT INTO briefs (
            brief_id, event_id, model, prompt_version, status, created_at, updated_at
        ) VALUES ('brf_old', 'evt_old', 'deepseek-r1:latest', 'v1', 'ok', ?, ?)
        """,
        (NOW, NOW),
    )

    initialize_schema(connection)

    columns = {
        str(row[1]) for row in connection.execute("PRAGMA table_info(briefs)")
    }
    assert {
        "what_happened",
        "review_status",
        "reviewed_at",
        "source_count",
        "publish_status",
        "published_at",
    } <= columns
    indexes = {
        str(item[1])
        for item in connection.execute("PRAGMA index_list(briefs)").fetchall()
    }
    assert "idx_briefs_review" in indexes
    assert "idx_briefs_publish" in indexes
    version = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0]
    assert version == "17"
    connection.row_factory = sqlite3.Row
    migrated = connection.execute(
        "SELECT review_status, reviewed_at, what_happened, publish_status "
        "FROM briefs WHERE brief_id='brf_old'"
    ).fetchone()
    assert migrated["review_status"] == "draft"
    assert migrated["reviewed_at"] == ""
    assert migrated["what_happened"] == ""
    assert migrated["publish_status"] == "pending"


def test_review_status_defaults_to_draft_and_filters_the_list():
    repo = Repository(connect(":memory:"))
    _seed(repo)
    row = repo.resolve_brief("evt_1")
    assert row["review_status"] == "draft"
    assert len(repo.list_briefs(review_status="draft")) == 1
    assert repo.list_briefs(review_status="approved") == []

    updated = repo.set_review_status("evt_1", "approved", now=LATER)
    assert updated["review_status"] == "approved"
    assert updated["reviewed_at"] == LATER
    assert repo.list_briefs(review_status="approved")[0]["event_id"] == "evt_1"
    assert repo.list_briefs(review_status="draft") == []

    reset = repo.set_review_status("brf_evt_1", "draft")
    assert reset["review_status"] == "draft"
    assert reset["reviewed_at"] == ""


def test_failed_briefs_cannot_be_reviewed_and_missing_ids_return_none():
    repo = Repository(connect(":memory:"))
    repo.insert_article(_record())
    repo.create_event(event_id="evt_bad", domain="law", title="T", event_date=None, now=NOW)
    repo.attach_article(
        event_id="evt_bad", article=_record(), similarity=1.0, now=NOW
    )
    repo.upsert_brief(_brief("evt_bad", status="error"))
    with pytest.raises(ValueError):
        repo.set_review_status("evt_bad", "approved", now=LATER)
    assert repo.set_review_status("evt_missing", "approved") is None


def test_brief_sources_returns_the_article_metadata():
    repo = Repository(connect(":memory:"))
    _seed(repo)
    sources = repo.brief_sources("evt_1")
    assert sources[0]["url"] == "https://example.test/a1"
    assert sources[0]["source"] == "barandbench"


def test_review_cli_marks_a_brief_approved(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    _seed(Repository(connection))
    connection.close()

    assert main(["review-brief", "evt_1", "--status", "approved", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["review_status"] == "approved"
    assert payload["reviewed_at"]

    connection = connect(tmp_path / "test.db")
    try:
        assert Repository(connection).resolve_brief("evt_1")["review_status"] == "approved"
    finally:
        connection.close()


def test_export_writes_only_approved_briefs_as_markdown(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    _seed(repo)
    connection.close()

    assert main(["export-briefs", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["exported"] == 0

    connection = connect(tmp_path / "test.db")
    Repository(connection).set_review_status("evt_1", "approved", now=LATER)
    connection.close()

    assert main(["export-briefs", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["exported"] == 1
    path = tmp_path / "exports" / "briefs"
    files = [item for item in path.glob("*.md") if not item.name.startswith("index")]
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "review_status: approved" in text
    assert "generated_at:" in text
    assert "exported_at:" in text
    assert "# Court holds founder liable" in text
    assert "## What happened" in text
    assert "source_count: 1" in text
    assert "multi_source: false" in text
    assert "Multiple sources" not in text
    assert "## Sources" in text
    assert "https://example.test/a1" in text
    assert "Generated 2026-11-07 12:00 UTC" in text

    assert (path / "feed.xml").is_file()
    feed_text = (path / "feed.xml").read_text(encoding="utf-8")
    assert "Court holds founder liable" in feed_text
    assert "multi-source" not in feed_text
    assert manifest["feed"].endswith("feed.xml")

    assert (path / "index-2026-11-07.md").is_file()
    assert (path / "index.md").is_file()
    index_text = (path / "index.md").read_text(encoding="utf-8")
    assert "# LexBrief — 7 November 2026" in index_text
    assert "Court holds founder liable" in index_text
    assert "review_status" not in index_text.lower()
    assert manifest["indexes"]
    assert manifest["latest_index"].endswith("index.md")

    assert main(["export-briefs", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["exported"] == 0
    assert manifest["skipped"] == 1

    assert main(["export-briefs", "--json", "--force"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["exported"] == 1

    assert main(["export-briefs", "--json", "--index", "none"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["indexes"] == []


def test_export_marks_a_multi_source_brief_and_feeds_it(
    monkeypatch, tmp_path, capsys
):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    first = _record("a1", source="livelaw")
    second = _record("a2", source="barandbench")
    repo.insert_article(first)
    repo.insert_article(second)
    repo.create_event(
        event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW
    )
    for article in (first, second):
        repo.attach_article(
            event_id="evt_1", article=article, similarity=1.0, now=NOW
        )
    assert repo.upsert_brief(_brief(source_count=2)) is True
    assert repo.resolve_brief("evt_1")["source_count"] == 2
    repo.set_review_status("evt_1", "approved", now=LATER)
    connection.close()

    assert main(["export-briefs", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["exported"] == 1

    path = tmp_path / "exports" / "briefs"
    brief = next(item for item in path.glob("*.md") if not item.name.startswith("index"))
    text = brief.read_text(encoding="utf-8")
    assert "source_count: 2" in text
    assert "multi_source: true" in text
    assert "**Multiple sources** — 2 articles from 2 publishers." in text
    # Three copies of each source URL, and each one has a job: the front matter (for a static site
    # generator), the Sources list (for the reader) and the JSON-LD isBasedOn array (for a crawler).
    assert text.count("https://example.test/a1") == 3
    assert text.count("https://example.test/a2") == 3
    assert '"isBasedOn"' in text

    feed = (path / "feed.xml").read_text(encoding="utf-8")
    assert "<category>multi-source</category>" in feed
    assert "Multiple sources: 2 articles from livelaw, barandbench." in feed
    assert manifest["feed"].endswith("feed.xml")


def test_list_briefs_filters_by_review_status(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    _seed(repo)
    repo.set_review_status("evt_1", "approved", now=LATER)
    connection.close()

    assert main(["list-briefs", "--review", "approved", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["review_status"] == "approved"

    assert main(["list-briefs", "--review", "draft", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def _seed_old_event(repo: Repository) -> None:
    old_article = _record("a2", published_at="2026-10-01T10:00:00+00:00")
    repo.insert_article(old_article)
    repo.create_event(
        event_id="evt_2",
        domain="law",
        title="Older event",
        event_date="2026-10-01T10:00:00+00:00",
        now=NOW,
    )
    repo.attach_article(
        event_id="evt_2", article=old_article, similarity=1.0, now=NOW
    )
    assert repo.upsert_brief(_brief("evt_2")) is True


def test_export_since_filters_on_event_date(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    _seed(repo)
    _seed_old_event(repo)
    repo.set_review_status("evt_1", "approved", now=LATER)
    repo.set_review_status("evt_2", "approved", now=LATER)
    connection.close()

    assert main(["export-briefs", "--since", "2026-11-01", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["since"] == "2026-11-01"
    assert manifest["exported"] == 1
    assert len(manifest["files"]) == 1
    assert "brf_evt_1" in manifest["files"][0]

    path = tmp_path / "exports" / "briefs"
    briefs = [item for item in path.glob("*.md") if not item.name.startswith("index")]
    assert len(briefs) == 1
    assert not (path / "index-2026-10-01.md").exists()

    assert main(["export-briefs", "--since", "not-a-date", "--json"]) == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_export_weekly_index_groups_the_iso_week(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    _seed(repo)
    repo.set_review_status("evt_1", "approved", now=LATER)
    connection.close()

    assert main(["export-briefs", "--index", "weekly", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["index"] == "weekly"
    indexes = list((tmp_path / "exports" / "briefs").glob("index-2026-W*.md"))
    assert len(indexes) == 1
    text = indexes[0].read_text(encoding="utf-8")
    assert "# LexBrief — Week " in text
    assert "Court holds founder liable" in text


def test_status_reports_last_run_counts_and_free_memory(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    repo = Repository(connection)
    _seed(repo)
    repo.set_review_status("evt_1", "approved", now=LATER)
    connection.close()

    reports = tmp_path / "reports" / "journalist"
    reports.mkdir(parents=True)
    (reports / "latest.json").write_text(
        json.dumps(
            {
                "run_id": "run_1",
                "status": "ok",
                "started_at": NOW,
                "finished_at": LATER,
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )

    assert main(["status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["last_run"]["status"] == "ok"
    assert payload["approved"] == 1
    assert payload["draft"] == 0
    assert payload["briefs_today"] in (0, 1)
    assert payload["free_ram_mb"] is None or payload["free_ram_mb"] >= 0
    assert payload["model"]["cost_inr"] == 0.0
    assert payload["model"]["state"] in ("unchecked", "TEMPORARILY_UNAVAILABLE")

    assert main(["status"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("last run 2026-11-07 13:00 UTC (ok)")
    assert "approved 1" in lines[0]
    assert "free " in lines[0]
    assert lines[1].startswith("model ")
    assert "cost ₹0" in lines[1]
