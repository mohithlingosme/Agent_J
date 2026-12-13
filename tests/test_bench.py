"""Offline tests for the DeepSeek benchmark harness.

No Ollama server is contacted: HTTP calls are replaced with small fakes, so this
suite can run on either machine and still verify metric math and control flow.
"""

from __future__ import annotations

import json

import pytest
import requests

from lexbrief import bench


class FakeJsonResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeStreamResponse:
    def __init__(self, lines: list[bytes], status_code: int = 200, text: str = ""):
        self._lines = lines
        self.status_code = status_code
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def iter_lines(self):
        yield from self._lines


def test_parse_contexts_sorts_and_deduplicates():
    assert bench.parse_contexts("8192, 2048, 4096, 2048") == [2048, 4096, 8192]


@pytest.mark.parametrize("raw", ["", "abc", "1024,abc", "100"])
def test_parse_contexts_rejects_bad_values(raw):
    with pytest.raises(ValueError):
        bench.parse_contexts(raw)


def test_stream_generate_computes_metrics(monkeypatch):
    lines = [
        json.dumps({"response": "{\"event\":"}).encode(),
        json.dumps({"thinking": "reasoning"}).encode(),
        json.dumps(
            {
                "response": "\"approved\"}",
                "done": True,
                "done_reason": "stop",
                "load_duration": 2_000_000_000,
                "prompt_eval_count": 100,
                "prompt_eval_duration": 500_000_000,
                "eval_count": 10,
                "eval_duration": 1_000_000_000,
                "total_duration": 3_500_000_000,
            }
        ).encode(),
    ]

    def fake_post(*args, **kwargs):
        return FakeStreamResponse(lines)

    monkeypatch.setattr(bench.requests, "post", fake_post)

    metrics = bench._stream_generate(
        base_url="http://localhost:11434",
        model="deepseek-r1:latest",
        prompt="hello",
        num_ctx=2048,
        num_predict=32,
        temperature=0.0,
        timeout=60.0,
        keep_alive=0,
    )

    assert metrics["load_seconds"] == 2.0
    assert metrics["prompt_eval_seconds"] == 0.5
    assert metrics["generated_tokens"] == 10
    assert metrics["prompt_tokens"] == 100
    assert metrics["tokens_per_second"] == 10.0
    assert metrics["content_chars"] == len('{"event":"approved"}')
    assert metrics["thinking_chars"] == len("reasoning")
    assert metrics["done_reason"] == "stop"
    assert metrics["wall_seconds"] >= 0.0


def test_stream_generate_surfaces_error_chunks(monkeypatch):
    monkeypatch.setattr(
        bench.requests,
        "post",
        lambda *args, **kwargs: FakeStreamResponse(
            [json.dumps({"error": "model not found"}).encode()]
        ),
    )

    with pytest.raises(RuntimeError, match="model not found"):
        bench._stream_generate(
            base_url="http://localhost:11434",
            model="deepseek-r1:latest",
            prompt="hello",
            num_ctx=2048,
            num_predict=32,
            temperature=0.0,
            timeout=60.0,
            keep_alive=0,
        )


def test_stream_generate_surfaces_http_errors(monkeypatch):
    monkeypatch.setattr(
        bench.requests,
        "post",
        lambda *args, **kwargs: FakeStreamResponse([], status_code=500, text="boom"),
    )

    with pytest.raises(RuntimeError, match="HTTP 500"):
        bench._stream_generate(
            base_url="http://localhost:11434",
            model="deepseek-r1:latest",
            prompt="hello",
            num_ctx=2048,
            num_predict=32,
            temperature=0.0,
            timeout=60.0,
            keep_alive=0,
        )


def test_server_status_accepts_installed_model(monkeypatch):
    def fake_get(url, timeout):
        if url.endswith("/api/version"):
            return FakeJsonResponse(200, {"version": "0.11.0"})
        return FakeJsonResponse(
            200, {"models": [{"name": "deepseek-r1:latest", "model": "deepseek-r1:latest"}]}
        )

    monkeypatch.setattr(bench.requests, "get", fake_get)

    status = bench.server_status("http://localhost:11434", "deepseek-r1:latest")

    assert status["reachable"] is True
    assert status["model_installed"] is True
    assert status["version"] == "0.11.0"


def test_server_status_reports_missing_model(monkeypatch):
    def fake_get(url, timeout):
        if url.endswith("/api/version"):
            return FakeJsonResponse(200, {"version": "0.11.0"})
        return FakeJsonResponse(200, {"models": [{"name": "llama3:latest"}]})

    monkeypatch.setattr(bench.requests, "get", fake_get)

    status = bench.server_status("http://localhost:11434", "deepseek-r1:latest")

    assert status["reachable"] is True
    assert status["model_installed"] is False


def test_server_status_reports_unreachable(monkeypatch):
    def fake_get(url, timeout):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(bench.requests, "get", fake_get)

    status = bench.server_status("http://localhost:11434", "deepseek-r1:latest")

    assert status["reachable"] is False
    assert "refused" in status["error"]


def test_recommend_picks_largest_context_above_ram_floor():
    cases = [
        {"num_ctx": 2048, "status": "ok", "memory_monitor": {"min_available_mb": 3000}},
        {"num_ctx": 4096, "status": "ok", "memory_monitor": {"min_available_mb": 1800}},
        {"num_ctx": 8192, "status": "ok", "memory_monitor": {"min_available_mb": 500}},
    ]

    recommendation = bench.recommend(cases, 1500)

    assert recommendation["safe"] is True
    assert recommendation["num_ctx"] == 4096


def test_recommend_refuses_when_every_case_breaks_the_floor():
    cases = [
        {"num_ctx": 2048, "status": "ok", "memory_monitor": {"min_available_mb": 400}},
    ]

    recommendation = bench.recommend(cases, 1500)

    assert recommendation["safe"] is False
    assert recommendation["num_ctx"] is None
    assert recommendation["observed_num_ctx"] == 2048


def test_recommend_handles_no_success():
    recommendation = bench.recommend(
        [{"num_ctx": 2048, "status": "error"}], 1500
    )

    assert recommendation["safe"] is False
    assert recommendation["num_ctx"] is None


def test_run_case_honors_ram_floor_argument(monkeypatch):
    from lexbrief.config import Settings

    settings = Settings.from_env()
    assert settings.min_free_ram_mb == 1500

    monkeypatch.setattr(bench, "unload_model", lambda *args, **kwargs: True)
    monkeypatch.setattr(bench.time, "sleep", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        bench,
        "system_memory",
        lambda: {"available_mb": 1000.0, "used_percent": 90},
    )

    skipped = bench.run_case(
        settings=settings,
        base_url="http://localhost:11434",
        context=2048,
        prompt="hello",
        num_predict=32,
        temperature=0.0,
        timeout=60.0,
        keep_loaded=True,
        force=False,
        min_free_ram_mb=2000,
    )
    assert skipped["status"] == "skipped_low_ram"
    assert "2000 MB floor" in skipped["error"]

    monkeypatch.setattr(
        bench,
        "_stream_generate",
        lambda **kwargs: {"wall_seconds": 0.0, "tokens_per_second": 1.0},
    )

    ran = bench.run_case(
        settings=settings,
        base_url="http://localhost:11434",
        context=2048,
        prompt="hello",
        num_predict=32,
        temperature=0.0,
        timeout=60.0,
        keep_loaded=True,
        force=False,
        min_free_ram_mb=500,
    )
    assert ran["status"] == "ok"


def test_memory_monitor_summary_uses_extremes():
    monitor = bench.MemoryMonitor()
    monitor._samples = [
        {"available_mb": 3000.0, "used_percent": 70},
        {"available_mb": 1200.0, "used_percent": 92},
        {"available_mb": 1800.0, "used_percent": 85},
    ]

    summary = monitor.summary

    assert summary["samples"] == 3
    assert summary["min_available_mb"] == 1200.0
    assert summary["max_used_percent"] == 92
    assert summary["start_available_mb"] == 3000.0


def test_dry_run_does_not_contact_ollama(monkeypatch, tmp_path, capsys):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("extract facts", encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("server must not be contacted during --dry-run")

    monkeypatch.setattr(bench, "server_status", forbidden)

    assert bench.main(["--dry-run", "--prompt-file", str(prompt)]) == 0
    assert "No request was sent" in capsys.readouterr().out


def test_check_mode_return_codes(monkeypatch, capsys):
    monkeypatch.setattr(
        bench,
        "server_status",
        lambda *args, **kwargs: {
            "base_url": "http://localhost:11434",
            "model": "deepseek-r1:latest",
            "reachable": True,
            "version": "0.11.0",
            "installed_models": ["deepseek-r1:latest"],
            "model_installed": True,
            "error": None,
        },
    )
    assert bench.main(["--check"]) == 0

    monkeypatch.setattr(
        bench,
        "server_status",
        lambda *args, **kwargs: {
            "base_url": "http://localhost:11434",
            "model": "deepseek-r1:latest",
            "reachable": True,
            "version": "0.11.0",
            "installed_models": [],
            "model_installed": False,
            "error": None,
        },
    )
    assert bench.main(["--check"]) == 1

    monkeypatch.setattr(
        bench,
        "server_status",
        lambda *args, **kwargs: {
            "base_url": "http://localhost:11434",
            "model": "deepseek-r1:latest",
            "reachable": False,
            "version": None,
            "installed_models": [],
            "model_installed": False,
            "error": "refused",
        },
    )
    assert bench.main(["--check"]) == 2
