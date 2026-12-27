"""SQLite schema and idempotent repository behaviour."""

from __future__ import annotations

import json

from lexbrief.processing.text import content_hash
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-06T00:00:00+00:00"
LATER = "2026-11-06T01:00:00+00:00"


def _record(
    article_id: str,
    url: str,
    *,
    text: str | None = None,
    title: str = "A title",
    published: str = "2026-11-05T00:00:00+00:00",
    domain: str = "law",
    source: str = "livelaw",
) -> dict:
    body = text or f"Body for {article_id}"
    return {
        "article_id": article_id,
        "source": source,
        "domain": domain,
        "url": url,
        "canonical_url": url,
        "title": title,
        "author": "",
        "published_at": published,
        "summary": "",
        "cleaned_text": body,
        "content_hash": content_hash(body),
        "content_chars": len(body),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _brief(event_id: str, *, status: str = "ok", headline: str = "Headline") -> dict:
    return {
        "brief_id": f"brf_{event_id}",
        "event_id": event_id,
        "model": "deepseek-r1:latest",
        "prompt_version": "extract-v1+brief-v1",
        "status": status,
        "headline": headline,
        "lead": "Lead sentence.",
        "body": "Body text.",
        "why_it_matters": "Because it does.",
        "key_points": ["one"],
        "caveats": [],
        "word_count": 3,
        "context": {"summary": "x"},
        "raw_output": "{}",
        "error": "boom" if status == "error" else "",
        "created_at": NOW,
        "updated_at": NOW,
    }


def test_schema_is_created_and_versioned():
    connection = connect(":memory:")
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"articles", "events", "event_sources", "briefs", "runs", "meta"} <= tables
        # v5 is additive: the original tables are untouched and the new ones appear.
        assert {
            "content_items",
            "content_versions",
            "content_states",
            "citations",
            "evidence_claims",
            "media_assets",
            "video_projects",
            "providers",
            "provider_calls",
            "jobs",
            "agent_runs",
        } <= tables
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "17"
    finally:
        connection.close()


def test_duplicate_url_and_duplicate_content_are_rejected():
    repo = Repository(connect(":memory:"))
    assert repo.insert_article(_record("a1", "https://x/1", text="same text")) is True
    assert repo.insert_article(_record("a2", "https://x/1", text="other")) is False
    assert repo.insert_article(_record("a3", "https://x/2", text="same text")) is False
    assert repo.article_count() == 1
    assert repo.find_existing(url="https://x/1")["article_id"] == "a1"


def test_attaching_articles_updates_count_and_keeps_the_newest_date():
    repo = Repository(connect(":memory:"))
    repo.insert_article(_record("a1", "https://x/1", published="2026-11-04T00:00:00+00:00"))
    repo.insert_article(_record("a2", "https://x/2", published="2026-11-05T00:00:00+00:00"))
    repo.create_event(
        event_id="evt_1", domain="law", title="T", event_date=None, now=NOW
    )
    assert repo.attach_article(
        event_id="evt_1",
        article=_record("a1", "https://x/1", published="2026-11-04T00:00:00+00:00"),
        similarity=1.0,
        now=NOW,
    )
    assert repo.attach_article(
        event_id="evt_1",
        article=_record("a2", "https://x/2", published="2026-11-05T00:00:00+00:00"),
        similarity=0.5,
        now=NOW,
    )
    assert repo.attach_article(
        event_id="evt_1",
        article=_record("a2", "https://x/2", published="2026-11-05T00:00:00+00:00"),
        similarity=0.5,
        now=NOW,
    ) is False
    event = repo.get_event("evt_1")
    assert event["article_count"] == 2
    assert event["event_date"] == "2026-11-05T00:00:00+00:00"
    assert [row["article_id"] for row in repo.event_articles("evt_1")] == ["a2", "a1"]


def test_unclustered_articles_are_reported_until_attached():
    repo = Repository(connect(":memory:"))
    repo.insert_article(_record("a1", "https://x/1"))
    repo.insert_article(_record("a2", "https://x/2"))
    assert [row["article_id"] for row in repo.unclustered_articles()] == ["a1", "a2"]
    repo.create_event(event_id="evt_1", domain="law", title="T", event_date=None, now=NOW)
    repo.attach_article(
        event_id="evt_1",
        article=_record("a1", "https://x/1"),
        similarity=1.0,
        now=NOW,
    )
    assert [row["article_id"] for row in repo.unclustered_articles()] == ["a2"]


def test_pending_events_exclude_a_successful_brief_and_retry_failures():
    repo = Repository(connect(":memory:"))
    repo.insert_article(_record("a1", "https://x/1"))
    repo.create_event(event_id="evt_1", domain="law", title="T", event_date=None, now=NOW)
    repo.attach_article(
        event_id="evt_1",
        article=_record("a1", "https://x/1"),
        similarity=1.0,
        now=NOW,
    )
    assert len(repo.pending_events(5)) == 1

    assert repo.upsert_brief(_brief("evt_1", status="error")) is True
    assert len(repo.pending_events(5)) == 1

    assert repo.upsert_brief(_brief("evt_1", status="ok")) is True
    assert repo.pending_events(5) == []
    assert repo.list_briefs(status="ok")[0]["headline"] == "Headline"


def test_pending_events_prefer_multi_publisher_clusters():
    repo = Repository(connect(":memory:"))
    older = [
        _record("a1", "https://x/1", source="livelaw", published="2026-11-04T00:00:00+00:00"),
        _record("a2", "https://x/2", source="barandbench", published="2026-11-04T00:00:00+00:00"),
        _record("a3", "https://x/3", source="mint", published="2026-11-06T00:00:00+00:00"),
    ]
    for article in older:
        repo.insert_article(article)
    repo.create_event(
        event_id="evt_multi", domain="law", title="T", event_date=None, now=NOW
    )
    for article in older[:2]:
        repo.attach_article(
            event_id="evt_multi", article=article, similarity=1.0, now=NOW
        )
    repo.create_event(
        event_id="evt_single", domain="business", title="T", event_date=None, now=NOW
    )
    repo.attach_article(
        event_id="evt_single", article=older[2], similarity=1.0, now=NOW
    )

    order = [event["event_id"] for event in repo.pending_events(5)]
    assert order == ["evt_multi", "evt_single"]


def test_successful_brief_is_immutable():
    repo = Repository(connect(":memory:"))
    repo.insert_article(_record("a1", "https://x/1"))
    repo.create_event(event_id="evt_1", domain="law", title="T", event_date=None, now=NOW)
    repo.attach_article(
        event_id="evt_1",
        article=_record("a1", "https://x/1"),
        similarity=1.0,
        now=NOW,
    )
    assert repo.upsert_brief(_brief("evt_1", headline="First")) is True
    assert repo.upsert_brief(_brief("evt_1", headline="Second")) is False
    assert repo.successful_brief("evt_1")["headline"] == "First"


def test_runs_are_recorded_and_finished():
    repo = Repository(connect(":memory:"))
    repo.start_run("run_1", "process-new", NOW)
    repo.finish_run("run_1", status="ok", stats={"new": 2}, finished_at=LATER)
    run = repo.recent_runs(1)[0]
    assert run["status"] == "ok"
    assert json.loads(run["stats_json"]) == {"new": 2}
    assert run["finished_at"] == LATER
