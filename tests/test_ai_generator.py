"""Event brief generation with a fake model client."""

from __future__ import annotations

import dataclasses
import json

import pytest

from lexbrief.ai.client import InsufficientMemory, ModelResult
from lexbrief.ai.generator import (
    assemble_material,
    extraction_materials,
    generate_event_brief,
    generate_pending,
    merge_contexts,
    normalize_brief,
    normalize_context,
)
from lexbrief.config import Settings
from lexbrief.processing.text import content_hash
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-06T00:00:00+00:00"
CONTEXT = {
    "summary": "The court granted bail and listed the matter for November 16.",
    "facts": ["The court granted bail.", "The next hearing is on November 16."],
    "numbers": ["7 days"],
    "dates": ["November 16"],
    "quotes": [{"text": "Notice be issued.", "speaker": "Justice Example"}],
    "parties": ["Delhi Court", "Delhi Police"],
    "legal_or_policy_points": ["Anticipatory bail"],
    "uncertainties": [],
}


def _settings(tmp_path) -> Settings:
    return dataclasses.replace(
        Settings.from_env(),
        data_root=tmp_path,
        database_file=tmp_path / "test.db",
        logs_root=tmp_path / "logs",
        reports_root=tmp_path / "reports",
    )


def _article(article_id: str, url: str, text: str, *, published: str) -> dict:
    return {
        "article_id": article_id,
        "source": "livelaw",
        "domain": "law",
        "url": url,
        "canonical_url": url,
        "title": "Delhi Court grants bail in a criminal case",
        "author": "Reporter",
        "published_at": published,
        "summary": "The court granted bail.",
        "cleaned_text": text,
        "content_hash": content_hash(text),
        "content_chars": len(text),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _repo_with_event(tmp_path) -> tuple[Repository, dict]:
    repo = Repository(connect(tmp_path / "test.db"))
    first = _article(
        "a1",
        "https://x/1",
        "The Delhi Court granted bail on Thursday. " * 40,
        published="2026-11-05T05:20:12+00:00",
    )
    second = _article(
        "a2",
        "https://x/2",
        "The same court listed the matter for November 16. " * 20,
        published="2026-11-05T06:41:21+00:00",
    )
    repo.insert_article(first)
    repo.insert_article(second)
    repo.create_event(
        event_id="evt_1",
        domain="law",
        title="Delhi Court grants bail",
        event_date="2026-11-05T05:20:12+00:00",
        now=NOW,
    )
    repo.attach_article(event_id="evt_1", article=first, similarity=1.0, now=NOW)
    repo.attach_article(event_id="evt_1", article=second, similarity=0.6, now=NOW)
    return repo, repo.get_event("evt_1")


def _brief_payload(words: int = 304) -> dict:
    return {
        "headline": "Delhi Court grants bail in criminal case",
        "lead": "A Delhi court granted bail on Thursday.",
        "what_happened": " ".join(f"fact{i}" for i in range(words - 6)),
        "why_it_matters": "The order affects the next stage of the case.",
        "key_points": ["Bail granted", "Hearing on November 16"],
        "caveats": ["The charges are yet to be tested."],
        "source_article_ids": ["a1", "a2"],
    }


class FakeClient:
    def __init__(self, payloads) -> None:
        self.payloads = list(payloads)
        self.calls: list[dict] = []

    def generate_json(self, prompt, *, system, num_predict, attempts=2):
        self.calls.append(
            {
                "prompt": prompt,
                "system": system,
                "num_predict": num_predict,
                "attempts": attempts,
            }
        )
        payload = self.payloads.pop(0)
        return ModelResult(
            payload=payload,
            raw=json.dumps(payload),
            thinking="",
            metrics={"wall_seconds": 1.0},
            attempts=1,
        )


class LowMemoryClient:
    def generate_json(self, prompt, **kwargs):
        raise InsufficientMemory("only 400 MB free")


def test_normalize_context_coerces_and_drops_empty_values():
    context = normalize_context(
        {
            "summary": "  A summary. ",
            "facts": ["one", "", "one", 2],
            "quotes": [{"text": "hello", "speaker": "judge"}, {"text": ""}, "junk"],
        }
    )
    assert context["summary"] == "A summary."
    assert context["facts"] == ["one", "2"]
    assert context["quotes"] == [
        {"text": "hello", "speaker": "judge"},
        {"text": "junk", "speaker": ""},
    ]
    with pytest.raises(ValueError):
        normalize_context({"summary": "", "facts": []})


def test_normalize_context_flattens_structured_numbers():
    context = normalize_context(
        {
            "summary": "S",
            "numbers": [
                {"value": "25.65", "unit": "%", "description": "net profit growth"}
            ],
        }
    )
    assert context["numbers"] == ["25.65 % net profit growth"]


def test_normalize_brief_composes_body_and_counts_words():
    brief = normalize_brief(_brief_payload())
    assert brief["word_count"] >= 300
    assert brief["body"].startswith("A Delhi court granted bail")
    assert brief["why_it_matters"] in brief["body"]
    with pytest.raises(ValueError):
        normalize_brief({"headline": "", "lead": "x", "what_happened": "y"})


def test_normalize_brief_accepts_paragraph_lists():
    payload = _brief_payload()
    payload["what_happened"] = ["First paragraph.", "Second paragraph."]
    brief = normalize_brief(payload)
    assert "First paragraph.\n\nSecond paragraph." in brief["body"]


def test_assemble_material_includes_every_source_and_samples_the_longest():
    articles = [
        _article("a1", "https://x/1", "A" * 9000, published="2026-11-05"),
        _article("a2", "https://x/2", "B" * 100, published="2026-11-05"),
    ]
    material = assemble_material(articles, max_chars=3000)
    assert "a1" in material and "a2" in material
    assert "PRIMARY ARTICLE a1" in material
    assert "[...]" in material
    assert "OTHER SOURCE a2" in material  # secondary summaries survive the budget


def test_merge_contexts_unions_and_deduplicates_facts():
    merged = merge_contexts(
        [
            {"summary": "First.", "facts": ["a", "b"], "quotes": [{"text": "q", "speaker": "s"}]},
            {"summary": "Second.", "facts": ["b", "c"], "quotes": [{"text": "q", "speaker": "s"}]},
        ]
    )
    assert merged["summary"] == "First."
    assert merged["facts"] == ["a", "b", "c"]
    assert merged["quotes"] == [{"text": "q", "speaker": "s"}]


def test_long_article_is_extracted_in_head_middle_tail_chunks(tmp_path):
    repo = Repository(connect(tmp_path / "chunk.db"))
    long_text = "A" * 20000
    article = _article("long1", "https://x/long", long_text, published="2026-11-05")
    repo.insert_article(article)
    repo.create_event(
        event_id="evt_long",
        domain="law",
        title="A long judgment",
        event_date="2026-11-05T00:00:00+00:00",
        now=NOW,
    )
    repo.attach_article(event_id="evt_long", article=article, similarity=1.0, now=NOW)
    client = FakeClient([CONTEXT, CONTEXT, CONTEXT, _brief_payload()])

    result = generate_event_brief(
        repo, _settings(tmp_path), repo.get_event("evt_long"), client, now=NOW
    )

    assert result["metrics"]["extraction_calls"] == 3
    assert len(client.calls) == 4
    for index, call in enumerate(client.calls[:3], start=1):
        assert f"(chunk {index}/3)" in call["prompt"]
    assert repo.successful_brief("evt_long") is not None


def test_short_article_uses_one_material_block(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    materials = extraction_materials(repo.event_articles(event["event_id"]))
    assert len(materials) == 1
    assert "PRIMARY ARTICLE" in materials[0]


def test_generate_event_brief_stores_the_brief_and_marks_the_event_done(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    client = FakeClient([CONTEXT, _brief_payload()])

    result = generate_event_brief(repo, _settings(tmp_path), event, client, now=NOW)

    assert result["status"] == "ok"
    stored = repo.successful_brief("evt_1")
    assert stored["headline"] == "Delhi Court grants bail in criminal case"
    assert stored["word_count"] >= 300
    assert json.loads(stored["context_json"])["summary"] == CONTEXT["summary"]
    assert "extraction_raw" in json.loads(stored["raw_output"])
    assert repo.get_event("evt_1")["status"] == "done"
    assert len(client.calls) == 2
    assert "fact extractor" in client.calls[0]["system"]
    assert "LexBrief" in client.calls[1]["system"]
    assert "SOURCE ARTICLE IDS: a2, a1" in client.calls[1]["prompt"]


def test_generate_event_brief_is_idempotent(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    settings = _settings(tmp_path)
    generate_event_brief(repo, settings, event, FakeClient([CONTEXT, _brief_payload()]))

    second_client = FakeClient([])
    result = generate_event_brief(repo, settings, event, second_client)

    assert result["status"] == "skipped"
    assert second_client.calls == []
    assert repo.brief_count(status="ok") == 1


def test_short_brief_is_rewritten_once(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    short = _brief_payload(words=12)
    client = FakeClient([CONTEXT, short, _brief_payload()])

    result = generate_event_brief(
        repo, _settings(tmp_path), event, client, now=NOW
    )

    assert result["status"] == "ok"
    assert result["word_count"] >= 300
    assert len(client.calls) == 3
    assert client.calls[2]["attempts"] == 1
    assert "between 300 and 450 words" in client.calls[2]["prompt"]


def test_generate_pending_stops_when_ram_is_low(tmp_path):
    repo, _ = _repo_with_event(tmp_path)
    report = generate_pending(
        _settings(tmp_path), repo, limit=2, client=LowMemoryClient()
    )
    assert report["skipped_low_ram"] == 1
    assert report["generated"] == 0
    assert report["events"][0]["status"] == "skipped_low_ram"
    assert len(repo.pending_events(5)) == 1


def test_generate_pending_writes_one_brief_and_removes_it_from_the_queue(tmp_path):
    repo, _ = _repo_with_event(tmp_path)
    report = generate_pending(
        _settings(tmp_path),
        repo,
        limit=1,
        client=FakeClient([CONTEXT, _brief_payload()]),
    )
    assert report["generated"] == 1
    assert report["requested"] == 1
    assert repo.pending_events(5) == []
    assert repo.brief_count(status="ok") == 1


def test_generate_pending_records_a_failure_without_crashing(tmp_path):
    repo, _ = _repo_with_event(tmp_path)
    report = generate_pending(
        _settings(tmp_path),
        repo,
        limit=1,
        client=FakeClient([{"summary": "", "facts": []}]),
    )
    assert report["failed"] == 1
    assert repo.successful_brief("evt_1") is None
    assert repo.list_briefs(status="error")[0]["status"] == "error"
    assert repo.get_event("evt_1")["status"] == "failed"
