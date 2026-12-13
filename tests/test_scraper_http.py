"""Polite HTTP policy: retries, backoff, delay, size cap — all without a network."""

from __future__ import annotations

import pytest

from lexbrief import policy
from lexbrief.scraper.http import FetchError, PoliteSession


class FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"ok", headers: dict[str, str] | None = None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}
        self.url = "https://www.business-standard.com/final"

    def iter_content(self, chunk_size: int):
        yield self.body

    def close(self) -> None:
        pass


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[str] = []
        self.headers: dict[str, str] = {}
        self.closed = False

    def get(self, url: str, **kwargs):
        self.calls.append(url)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        self.closed = True


def _session(responses, *, delay=0.0, retries=3, max_bytes=5_000_000):
    sleeps: list[float] = []
    fake = FakeSession(responses)
    polite = PoliteSession(
        user_agent="LexBrief/test",
        timeout=5,
        delay=delay,
        retries=retries,
        max_bytes=max_bytes,
        sleep=sleeps.append,
        session=fake,
    )
    return polite, fake, sleeps


def test_successful_request_returns_text_and_content():
    polite, fake, sleeps = _session([FakeResponse(body="héllo".encode("utf-8"), headers={"content-type": "text/html; charset=utf-8"})])
    result = polite.get("https://www.business-standard.com/")
    assert result.status_code == 200
    assert result.text == "héllo"
    assert fake.calls == ["https://www.business-standard.com/"]
    assert sleeps == []


def test_server_error_is_retried_then_succeeds():
    polite, fake, _ = _session([FakeResponse(500), FakeResponse(200, b"second")], retries=2)
    result = polite.get("https://www.business-standard.com/")
    assert result.content == b"second"
    assert len(fake.calls) == 2


def test_retry_after_is_honoured():
    polite, fake, sleeps = _session(
        [FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, b"ok")],
        retries=2,
    )
    polite.get("https://www.business-standard.com/")
    assert 7.0 in sleeps
    assert len(fake.calls) == 2


def test_client_error_is_not_retried():
    polite, fake, _ = _session([FakeResponse(404)], retries=3)
    with pytest.raises(FetchError) as excinfo:
        polite.get("https://www.business-standard.com/missing")
    assert excinfo.value.status == 404
    assert len(fake.calls) == 1


def test_network_exception_is_retried():
    import requests

    polite, fake, _ = _session(
        [requests.ConnectionError("reset"), FakeResponse(200, b"ok")], retries=2
    )
    assert polite.get("https://www.business-standard.com/").content == b"ok"
    assert len(fake.calls) == 2


def test_response_is_capped():
    polite, _, _ = _session([FakeResponse(body=b"x" * 5000)], max_bytes=1024)
    result = polite.get("https://www.business-standard.com/")
    assert result.truncated is True
    assert len(result.content) == 1024


def test_delay_is_applied_between_requests():
    polite, _, sleeps = _session([FakeResponse(), FakeResponse()], delay=2.0)
    polite.get("https://www.business-standard.com/1")
    polite.get("https://www.business-standard.com/2")
    assert len(sleeps) == 1
    assert 1.9 <= sleeps[0] <= 2.1


def test_context_manager_closes_the_underlying_session():
    polite, fake, _ = _session([])
    with polite:
        pass
    assert fake.closed is True


def test_a_metered_host_is_refused_before_any_request():
    polite, fake, _ = _session([FakeResponse()])
    with pytest.raises(policy.PolicyViolation, match="metered or billing-gated"):
        polite.get("https://api.openai.com/v1/chat/completions")
    assert fake.calls == [], "the policy check must run before the socket opens"


def test_an_unknown_host_is_refused_before_any_request():
    polite, fake, _ = _session([FakeResponse()])
    with pytest.raises(policy.PolicyViolation, match="allow-list"):
        polite.get("https://some-random-proxy.example/feed")
    assert fake.calls == []


def test_a_redirect_off_the_allow_list_is_refused():
    response = FakeResponse()
    response.url = "https://metered-gpu.example/result"
    polite, _, _ = _session([response])
    with pytest.raises(policy.PolicyViolation):
        polite.get("https://www.business-standard.com/article/1")
