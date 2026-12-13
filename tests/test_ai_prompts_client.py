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
    def __init__(self, responses, *, loaded=(), releases: bool = True) -> None:
        self.responses = list(responses)
        self.loaded = list(loaded)
        self.calls: list[tuple[str, dict]] = []
        self.unloads: list[dict] = []
        self.ps_reads = 0
        # False stands for a server that accepts the release and keeps the weights.
        self.releases = releases

    def post(self, url, **kwargs):
        payload = kwargs.get("json") or {}
        if payload.get("keep_alive") == 0:
            # A release is not a generation. It must not eat a queued model answer,
            # must not count as the call the test is about, and must be asked once.
            self.unloads.append(payload)
            if self.releases:
                self.loaded = []
            return FakeStatusResponse({"done": True})
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        assert url.endswith("/api/ps")
        self.ps_reads += 1
        return FakeStatusResponse({"models": [{"name": name} for name in self.loaded]})


class MutableMemory:
    def __init__(self, available: int) -> None:
        self.available = available

    def __call__(self):
        return {"available_mb": self.available}


class SequenceMemory:
    """Free RAM that differs between the gate and its recheck.

    The release path reads memory twice, and the whole point of #123 is that the
    second figure is a different number from the first, so a constant probe cannot
    express it. The last value repeats, so an unexpected extra read is visible as a
    wrong floor rather than an IndexError.
    """

    def __init__(self, values) -> None:
        self.values = [float(value) for value in values]
        self.reads = 0

    def __call__(self):
        value = self.values[min(self.reads, len(self.values) - 1)]
        self.reads += 1
        return {"available_mb": value}


def _no_wait(_seconds: float) -> None:
    """The release poll must not cost a test ten seconds of real waiting."""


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
    assert EXTRACTION_PROMPT_VERSION == "extract-v3"


def test_brief_prompt_contains_source_ids_and_word_limit():
    prompt = brief_prompt(context={"summary": "S"}, article_ids=["a1", "a2"])
    assert "SOURCE ARTICLE IDS: a1, a2" in prompt
    assert "300-450 words" in prompt
    assert '"what_happened"' in prompt
    assert BRIEF_PROMPT_VERSION == "brief-v3"


def test_length_repair_instruction_reports_the_previous_word_count():
    assert "412 words" in length_repair_instruction(412)
    # The no-profile render is the literal this module shipped with, and #116 must not have moved it.
    assert "total between 300 and 450 words" in length_repair_instruction(412)
    assert (
        "total between 200 and 260 words"
        in length_repair_instruction(412, body_words=[200, 260])
    )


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
    # Nothing is resident on a cold call, so there is nothing this client may release
    # to manufacture headroom: the recovery in #123 is for a model already in RAM.
    assert http.unloads == []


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
    # The second call was refused, but only after spending its one chance: it asked
    # the resident model to leave, and 100 MB was still under the load floor without
    # it. The release is not the call, so the generation count above stays at one.
    assert len(http.unloads) == 1


def test_a_resident_block_releases_the_model_and_still_makes_the_call():
    """The #123 case: the weights are the obstacle, so removing them opens the gate."""
    http = FakeHTTP(
        [FakeResponse(_lines('{"summary": "after the release"}'))],
        loaded=["deepseek-r1:latest"],
    )
    client = OllamaClient(
        Settings.from_env(),
        http=http,
        memory_probe=SequenceMemory([168, 5152]),
        sleep=_no_wait,
    )
    result = client.generate_json("prompt", system="system", num_predict=100)

    assert result.payload == {"summary": "after the release"}
    assert http.unloads == [{"model": Settings.from_env().model, "keep_alive": 0}]
    assert len(http.calls) == 1
    assert result.available_mb == 5152.0
    # Gone from RAM means the cold path again, so the governing number is the load
    # floor rather than the 256 MB headroom that just refused the call.
    assert result.metrics["ram_floor_mb"] == Settings.from_env().min_free_ram_mb
    record = result.metrics["model_released_for_ram"]
    assert record["released"] is True
    assert record["before_mb"] == 168.0
    assert record["after_mb"] == 5152.0


def test_a_release_that_recovers_nothing_defers_naming_both_readings():
    settings = Settings.from_env()
    http = FakeHTTP([], loaded=["deepseek-r1:latest"])
    client = OllamaClient(
        settings,
        http=http,
        memory_probe=SequenceMemory([168, 400]),
        sleep=_no_wait,
    )
    with pytest.raises(InsufficientMemory) as excinfo:
        client.generate_json("prompt", system="system", num_predict=100)
    message = str(excinfo.value)
    assert http.calls == []
    assert len(http.unloads) == 1
    # A deferral the owner has to interpret is a deferral that names the release,
    # both figures, and which floor each belongs to.
    assert "only 168.0 MB free" in message
    assert f"below the {RESIDENT_MIN_FREE_MB} MB inference headroom" in message
    assert (
        f"releasing it left 400.0 MB free against the {settings.min_free_ram_mb} MB load floor"
        in message
    )


def test_a_model_that_refuses_to_leave_defers_once_and_says_so():
    http = FakeHTTP([], loaded=["deepseek-r1:latest"], releases=False)
    client = OllamaClient(
        Settings.from_env(),
        http=http,
        memory_probe=SequenceMemory([168]),
        sleep=_no_wait,
    )
    with pytest.raises(InsufficientMemory) as excinfo:
        client.generate_json("prompt", system="system", num_predict=100)
    message = str(excinfo.value)
    assert http.calls == []
    assert len(http.unloads) == 1, "the release is asked for once, not retried in a loop"
    assert "still in memory" in message
    assert f"{10.0} s after a release request" in message


def test_a_release_waits_for_the_model_lock_rather_than_stomping_on_a_call(monkeypatch):
    """One model call at a time is the rule, and a release is a call-shaped action.

    Dropping weights another thread is generating with would corrupt a different
    request to save this one, so the lock is taken or the release is not attempted —
    and the refusal says that, rather than blaming free RAM alone.
    """

    class HeldLock:
        def __init__(self) -> None:
            self.attempts = 0

        def acquire(self, *, timeout=None):
            self.attempts += 1
            return False

        def release(self):
            raise AssertionError("a lock that was never acquired cannot be released")

    held = HeldLock()
    monkeypatch.setattr("lexbrief.ai.client._MODEL_CALL_LOCK", held)
    http = FakeHTTP([], loaded=["deepseek-r1:latest"])
    client = OllamaClient(
        Settings.from_env(),
        http=http,
        memory_probe=lambda: {"available_mb": 168},
        sleep=_no_wait,
    )
    with pytest.raises(InsufficientMemory) as excinfo:
        client.generate_json("prompt", system="system", num_predict=100)
    assert held.attempts == 1
    assert http.unloads == []
    assert http.calls == []
    assert "another model call holds the lock" in str(excinfo.value)


def test_asking_about_memory_never_releases_it():
    """``orchestrator.py``'s pre-flight asks a question; only a call may spend the model."""
    http = FakeHTTP([], loaded=["deepseek-r1:latest"])
    client = OllamaClient(
        Settings.from_env(),
        http=http,
        memory_probe=lambda: {"available_mb": 168},
        sleep=_no_wait,
    )
    with pytest.raises(InsufficientMemory):
        client.check_memory()
    assert http.unloads == []
    assert http.calls == []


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
