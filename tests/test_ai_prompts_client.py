"""Prompt contracts and Ollama transport behaviour, without a live server."""

from __future__ import annotations

import json

import pytest

from lexbrief.ai.client import (
    RESIDENT_MIN_FREE_MB,
    InsufficientMemory,
    InvalidModelOutput,
    OllamaClient,
    OllamaModelMissing,
    parse_json_object,
)
from lexbrief.ai.prompts import (
    BRIEF_PROMPT_VERSION,
    EXTRACTION_PROMPT_VERSION,
    brief_prompt,
    extraction_prompt,
    length_repair_instruction,
)
from lexbrief.config import Settings

FINAL = {
    "done": True,
    "eval_count": 10,
    "eval_duration": 1_000_000_000,
    "total_duration": 2_000_000_000,
    "prompt_eval_count": 100,
    "prompt_eval_duration": 500_000_000,
    "load_duration": 100_000_000,
}


class FakeResponse:
    def __init__(self, lines, *, status_code: int = 200, text: str = "") -> None:
        self._lines = list(lines)
        self.status_code = status_code
        self.text = text
        self.closed = False

    def iter_lines(self):
        return iter(self._lines)

    def close(self) -> None:
        self.closed = True


class FakeStatusResponse:
    status_code = 200

    def __init__(self, payload) -> None:
        self._payload = payload

    def json(self):
        return self._payload


class FakeHTTP:
    def __init__(self, responses, *, loaded=()) -> None:
        self.responses = list(responses)
        self.loaded = list(loaded)
        self.calls: list[tuple[str, dict]] = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        assert url.endswith("/api/ps")
        return FakeStatusResponse({"models": [{"name": name} for name in self.loaded]})


class MutableMemory:
    def __init__(self, available: int) -> None:
        self.available = available

    def __call__(self):
        return {"available_mb": self.available}


def _lines(content: str):
    return [
        json.dumps({"response": content}).encode("utf-8"),
        json.dumps(FINAL).encode("utf-8"),
    ]


def _client(http: FakeHTTP, *, available: int = 5000) -> OllamaClient:
    return OllamaClient(
        Settings.from_env(),
        http=http,
        memory_probe=lambda: {"available_mb": available},
    )


def test_parse_json_object_accepts_bare_fenced_and_surrounded_objects():
    assert parse_json_object('{"a": 1}') == {"a": 1}
    assert parse_json_object('```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json_object('reasoning first\n{"a": 3}\ntrailing') == {"a": 3}


def test_parse_json_object_rejects_non_objects_and_garbage():
    with pytest.raises(InvalidModelOutput):
        parse_json_object("[1, 2]")
    with pytest.raises(InvalidModelOutput):
        parse_json_object("no json here")


def test_extraction_prompt_contains_the_json_contract():
    prompt = extraction_prompt(
        domain="law", title="A case", event_date=None, material="Body"
    )
    assert "DOMAIN: law" in prompt
    assert "DATE: unknown" in prompt
    for field in ("summary", "facts", "numbers", "dates", "quotes", "parties"):
        assert f'"{field}"' in prompt
    assert EXTRACTION_PROMPT_VERSION == "extract-v2"


def test_brief_prompt_contains_source_ids_and_word_limit():
    prompt = brief_prompt(context={"summary": "S"}, article_ids=["a1", "a2"])
    assert "SOURCE ARTICLE IDS: a1, a2" in prompt
    assert "300-450 words" in prompt
    assert '"what_happened"' in prompt
    assert BRIEF_PROMPT_VERSION == "brief-v2"


def test_length_repair_instruction_reports_the_previous_word_count():
    assert "412 words" in length_repair_instruction(412)


def test_client_sends_the_fixed_model_and_expected_options():
    http = FakeHTTP([FakeResponse(_lines('{"summary": "ok"}'))])
    result = _client(http).generate_json("prompt", system="system", num_predict=123)

    assert result.payload == {"summary": "ok"}
    assert result.attempts == 1
    assert result.metrics["tokens_per_second"] == 10.0
    url, kwargs = http.calls[0]
    payload = kwargs["json"]
    assert url.endswith("/api/generate")
    assert payload["model"] == "deepseek-r1:latest"
    assert payload["format"] == "json"
    assert payload["think"] is False
    assert payload["options"]["num_predict"] == 123
    assert payload["options"]["num_ctx"] == Settings.from_env().ollama_max_ctx
    assert payload["keep_alive"] == Settings.from_env().ollama_keep_alive


def test_low_ram_blocks_the_request_before_http():
    http = FakeHTTP([])
    with pytest.raises(InsufficientMemory):
        _client(http, available=100).generate_json(
            "prompt", system="system", num_predict=100
        )
    assert http.calls == []


def test_already_loaded_model_uses_inference_headroom():
    http = FakeHTTP(
        [FakeResponse(_lines('{"summary": "warm"}'))],
        loaded=["deepseek-r1:latest"],
    )
    result = _client(http, available=900).generate_json(
        "prompt", system="system", num_predict=100
    )
    assert result.metrics["ram_floor_mb"] == RESIDENT_MIN_FREE_MB


def test_warm_call_uses_inference_headroom_for_the_next_stage():
    http = FakeHTTP(
        [
            FakeResponse(_lines('{"summary": "first"}')),
            FakeResponse(_lines('{"summary": "second"}')),
        ]
    )
    memory = MutableMemory(5000)
    client = OllamaClient(Settings.from_env(), http=http, memory_probe=memory)
    first = client.generate_json("prompt", system="system", num_predict=100)
    assert first.metrics["ram_floor_mb"] == Settings.from_env().min_free_ram_mb

    memory.available = 900
    second = client.generate_json("prompt", system="system", num_predict=100)
    assert second.payload == {"summary": "second"}
    assert second.metrics["ram_floor_mb"] == RESIDENT_MIN_FREE_MB


def test_warm_model_still_blocks_below_inference_headroom():
    http = FakeHTTP([FakeResponse(_lines('{"summary": "first"}'))])
    memory = MutableMemory(5000)
    client = OllamaClient(Settings.from_env(), http=http, memory_probe=memory)
    client.generate_json("prompt", system="system", num_predict=100)

    memory.available = 100
    with pytest.raises(InsufficientMemory):
        client.generate_json("prompt", system="system", num_predict=100)
    assert len(http.calls) == 1


def test_invalid_json_is_repaired_once():
    http = FakeHTTP(
        [
            FakeResponse(_lines("this is not json")),
            FakeResponse(_lines('{"summary": "repaired"}')),
        ]
    )
    result = _client(http).generate_json("prompt", system="system", num_predict=100)
    assert result.attempts == 2
    assert result.payload == {"summary": "repaired"}
    assert len(http.calls) == 2
    assert "valid JSON" in http.calls[1][1]["json"]["prompt"]


def test_missing_model_is_a_typed_error():
    http = FakeHTTP(
        [FakeResponse([], status_code=404, text='{"error": "model not found"}')]
    )
    with pytest.raises(OllamaModelMissing):
        _client(http).generate_json("prompt", system="system", num_predict=100)


def test_stream_without_done_chunk_is_an_error():
    http = FakeHTTP([FakeResponse([json.dumps({"response": "{}"}).encode()])])
    with pytest.raises(Exception):
        _client(http).generate_json("prompt", system="system", num_predict=100)
