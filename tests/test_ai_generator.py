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
from lexbrief.content import profiles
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

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        self.calls.append(
            {
                "prompt": prompt,
                "system": system,
                "num_predict": num_predict,
                "attempts": attempts,
                **labels,
            }
        )
        payload = self.payloads.pop(0)
        # A payload that is an exception is the call failing rather than answering badly, which is the
        # difference the repair path has to get right.
        if isinstance(payload, BaseException):
            raise payload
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
    assert stored["source_count"] == 2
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


def test_a_refused_length_repair_keeps_the_brief_it_was_given(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    short = _brief_payload(words=12)
    settings = _settings(tmp_path)
    client = FakeClient([CONTEXT, short, InsufficientMemory("only 200 MB free")])

    result = generate_event_brief(repo, settings, event, client, now=NOW)

    assert result["status"] == "ok"
    assert result["word_count"] < 280  # outside the band, and stored anyway
    repair = result["metrics"]["length_repair"]
    assert repair["error"].startswith("InsufficientMemory:")
    assert repair["from_words"] == repair["kept_words"] == result["word_count"]
    assert tuple(repair["band"]) == profiles.repair_band(repo.conn)
    assert len(client.calls) == 3
    assert client.calls[2]["stage"] == "brief-length-repair"
    assert client.calls[2]["attempts"] == 1

    stored = repo.successful_brief("evt_1")
    assert stored is not None
    assert stored["word_count"] == result["word_count"]
    assert json.loads(stored["raw_output"])["length_repair"] == repair
    assert repo.get_event("evt_1")["status"] == "done"
    log = (settings.logs_root / "ai.log").read_text(encoding="utf-8")
    assert "brief length repair failed event=evt_1: InsufficientMemory" in log
    assert "keeping the" in log and "word brief outside the" in log


def test_a_length_repair_that_answers_badly_keeps_the_first_brief(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    settings = _settings(tmp_path)
    client = FakeClient(
        [CONTEXT, _brief_payload(words=12), {"headline": "", "lead": ""}]
    )

    result = generate_event_brief(repo, settings, event, client, now=NOW)

    assert result["status"] == "ok"
    assert result["metrics"]["length_repair"]["error"].startswith("InvalidModelOutput")
    assert repo.successful_brief("evt_1")["word_count"] == result["word_count"]


def test_a_brief_already_in_band_records_no_repair(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    settings = _settings(tmp_path)

    result = generate_event_brief(
        repo, settings, event, FakeClient([CONTEXT, _brief_payload()]), now=NOW
    )

    assert "length_repair" not in result["metrics"]
    assert "length_repair" not in json.loads(
        repo.successful_brief("evt_1")["raw_output"]
    )


def test_a_repair_that_lands_further_from_the_band_keeps_the_first_draft(tmp_path):
    """The live install did this for real: 232 words repaired to 173 against a 280-550 band.

    Both drafts are out of band, so the old code's only test — ``did the repair answer`` — passed and
    the worse draft was stored as ``status: ok`` after 357 s of the only model. The rule now is that
    a repair has to leave the brief nearer the band than it found it, or it does not replace it.
    """
    repo, event = _repo_with_event(tmp_path)
    settings = _settings(tmp_path)
    client = FakeClient([CONTEXT, _brief_payload(words=232), _brief_payload(words=173)])

    result = generate_event_brief(repo, settings, event, client, now=NOW)

    repair = result["metrics"]["length_repair"]
    assert repair["kept"] == "original"
    assert repair["from_words"] == result["word_count"]
    assert repair["from_words"] > repair["to_words"]  # asked to grow, it shrank
    assert repair["band"] == list(profiles.repair_band(repo.conn))

    stored = repo.successful_brief("evt_1")
    assert stored["word_count"] == repair["from_words"]
    assert json.loads(stored["raw_output"])["length_repair"] == repair

    log = (settings.logs_root / "ai.log").read_text(encoding="utf-8")
    assert (
        f"brief length repair backfired event=evt_1: {repair['from_words']} -> "
        f"{repair['to_words']} words against the "
    ) in log
    assert "keeping the draft that was nearer it" in log
    assert f"kept {repair['from_words']} (nearer the band)" in log


def test_a_repair_that_reaches_the_band_is_the_one_kept(tmp_path):
    repo, event = _repo_with_event(tmp_path)
    client = FakeClient([CONTEXT, _brief_payload(words=12), _brief_payload(words=340)])

    result = generate_event_brief(repo, _settings(tmp_path), event, client, now=NOW)

    band = profiles.repair_band(repo.conn)
    assert band[0] <= result["word_count"] <= band[1]
    assert result["metrics"]["length_repair"]["kept"] == "repaired"
    assert repo.successful_brief("evt_1")["word_count"] == result["word_count"]


def test_a_repair_of_the_same_length_replaces_the_draft_it_answered(tmp_path):
    """Equally far out is not equally good: the newer text is the one the owner asked for."""
    repo, event = _repo_with_event(tmp_path)
    client = FakeClient(
        [
            CONTEXT,
            _brief_payload(words=232),
            {**_brief_payload(words=232), "headline": "Rewritten on the repair call"},
        ]
    )

    result = generate_event_brief(repo, _settings(tmp_path), event, client, now=NOW)

    assert result["metrics"]["length_repair"]["kept"] == "repaired"
    assert repo.successful_brief("evt_1")["headline"] == "Rewritten on the repair call"


def test_the_repair_instruction_asks_for_the_approved_body_range(tmp_path):
    """#116: the band moved with an approved profile and the repair text used to stay behind.

    ``profiles`` derives the repair trigger from ``body_words`` and documents why — a prompt that
    says one range and a trigger that says another is two numbers somebody has to remember. The
    instruction was the third number nobody was remembering.
    """
    repo, event = _repo_with_event(tmp_path)
    profiles.set_fields(repo.conn, {"body_words": [200, 260]}, actor="mohith")
    client = FakeClient([CONTEXT, _brief_payload(words=12), _brief_payload(words=230)])

    result = generate_event_brief(repo, _settings(tmp_path), event, client, now=NOW)

    assert "total between 200 and 260 words" in client.calls[2]["prompt"]
    assert tuple(profiles.repair_band(repo.conn)) == (180, 360)
    assert result["metrics"]["length_repair"]["kept"] == "repaired"


def test_a_brief_is_stamped_when_it_is_written(tmp_path, monkeypatch):
    """No production caller passes ``now``, so the row gets the clock the write happens under."""
    from lexbrief.ai import generator as generator_module

    repo, event = _repo_with_event(tmp_path)
    clock = iter(
        ["2026-12-12T18:01:09+00:00", "2026-12-12T18:22:47+00:00"]
    )  # entry, then 21 min 38 s of model calls later
    monkeypatch.setattr(generator_module, "utc_now", lambda: next(clock))

    result = generate_event_brief(repo, _settings(tmp_path), event, FakeClient([CONTEXT, _brief_payload()]))

    assert result["status"] == "ok"
    stored = repo.successful_brief("evt_1")
    assert stored["created_at"] == stored["updated_at"] == "2026-12-12T18:22:47+00:00"
    assert repo.get_event("evt_1")["updated_at"] == "2026-12-12T18:22:47+00:00"


def test_an_injected_stamp_is_still_honoured_exactly(tmp_path):
    """The evaluation harness passes its own moment; nothing here may start ignoring it."""
    repo, event = _repo_with_event(tmp_path)
    generate_event_brief(
        repo, _settings(tmp_path), event, FakeClient([CONTEXT, _brief_payload()]), now=NOW
    )
    stored = repo.successful_brief("evt_1")
    assert stored["created_at"] == stored["updated_at"] == NOW
    assert repo.get_event("evt_1")["updated_at"] == NOW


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
