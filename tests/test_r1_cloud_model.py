"""R1: the metered cloud model path — policy, adapter, gateway ledger and hard stop.

Everything here runs offline with a fake HTTP transport and an in-memory database:
no request leaves the process, no real credential is read, no live data is touched.
The tests prove four things the R1 exit gate asks for:

* the policy admits exactly one metered route shape (``cloud_model`` on the
  configured provider's own host) and keeps every other metered host blocked;
* the cloud adapter speaks each provider's request shape, parses usage, retries only
  a 429 within its Retry-After bound, and never retries a timeout;
* the gateway refuses before dispatch when the ledger, price, FX rate or credential
  does not allow the call (``BLOCKED_BUDGET`` and zero provider calls), and warns
  inside the ₹640 band while still recording real non-zero cost rows below ₹800;
* the default local Ollama configuration stays zero-cost and untouched.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest
import requests

from lexbrief import budget, policy
from lexbrief.ai.client import InvalidModelOutput
from lexbrief.ai.cloud import (
    CloudAuthError,
    CloudModelClient,
    CloudRateLimitError,
    CloudRequestError,
    CloudUnavailableError,
)
from lexbrief.ai.gateway import (
    CAUSE_BUDGET,
    CAUSE_CREDENTIAL,
    CAUSE_UNREACHABLE,
    STATUS_INVALID,
    STATUS_OK,
    STATUS_REFUSED,
    STATUS_UNAVAILABLE,
    ModelGateway,
    ModelRequest,
    as_json,
)
from lexbrief.ai.prompts import REPAIR_INSTRUCTION
from lexbrief.config import Settings
from lexbrief.providers import CallOutcome, ProviderRegistry
from lexbrief.providers.catalogue import CATALOGUE, validate
from lexbrief.storage.repo import connect

MODEL = "claude-haiku-5.5"
FX = 88.5


# -- fixtures and fakes ---------------------------------------------------------


@pytest.fixture()
def conn():
    connection = connect(":memory:", shared=True)
    yield connection
    connection.close()


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None, headers=None):
        self.status_code = status_code
        self.text = text if text is not None else json.dumps(payload or {})
        self.headers = headers or {}


class FakeHttp:
    """Records every POST and replays a scripted list of responses or exceptions."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls: list[dict] = []

    def post(self, url, *, json=None, headers=None, timeout=None):
        self.calls.append(
            {"url": url, "json": json, "headers": dict(headers or {}), "timeout": timeout}
        )
        if not self.script:
            raise AssertionError("unexpected extra HTTP call")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _anthropic_body(text: str, *, input_tokens=1000, output_tokens=500, cached=100) -> str:
    return json.dumps(
        {
            "id": "msg_test_1",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_input_tokens": cached,
            },
        }
    )


def _openai_body(text: str, *, prompt=800, completion=200, cached=50) -> str:
    return json.dumps(
        {
            "id": "chatcmpl_test_1",
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "prompt_tokens_details": {"cached_tokens": cached},
            },
        }
    )


def _google_body(text: str, *, prompt=700, out=150, cached=20) -> str:
    return json.dumps(
        {
            "responseId": "resp_test_1",
            "candidates": [
                {"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}
            ],
            "usageMetadata": {
                "promptTokenCount": prompt,
                "candidatesTokenCount": out,
                "cachedContentTokenCount": cached,
            },
        }
    )


def cloud_settings(
    monkeypatch,
    tmp_path,
    *,
    provider="anthropic",
    model=MODEL,
    fx=FX,
    credential="anthropic-api-key",
    **extra,
):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_MODEL_PROVIDER", provider)
    monkeypatch.setenv("LEXBRIEF_CLOUD_MODEL", model)
    monkeypatch.setenv("LEXBRIEF_FX_INR_PER_USD", str(fx))
    if credential:
        monkeypatch.setenv("LEXBRIEF_CLOUD_CREDENTIAL", credential)
    for key, value in extra.items():
        monkeypatch.setenv(key, str(value))
    return Settings.from_env()


def request(prompt="Return JSON.", *, num_predict=64, attempts=2):
    return ModelRequest(
        prompt=prompt,
        system="You are a test.",
        num_predict=num_predict,
        stage="brief",
        agent="journalist",
        item_id="evt_r1",
        prompt_version="v3",
        attempts=attempts,
    )


def seed_spend(conn, inr: float, *, month: str | None = None) -> None:
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, usd, fx_rate, inr,"
        " created_at) VALUES (?, ?, 'anthropic', ?, ?, ?, ?, ?)",
        (
            f"led_seed_{inr:.4f}_{month or budget.month_key()}",
            month or budget.month_key(),
            MODEL,
            inr / FX,
            FX,
            inr,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )


def expected_inr(input_tokens, output_tokens, cached_tokens=0, *, fx=FX) -> float:
    usd = (
        (input_tokens - cached_tokens) * 0.10
        + cached_tokens * 0.01
        + output_tokens * 0.50
    ) / 1_000_000.0
    return usd * fx


# -- policy: one metered route shape, nothing else opened -----------------------


def test_cloud_model_guard_admits_only_the_configured_providers_own_host() -> None:
    assert policy.guard(
        "https://api.anthropic.com/v1/messages", capability="cloud_model", provider="anthropic"
    )
    assert policy.guard(
        "https://api.openai.com/v1/chat/completions", capability="cloud_model", provider="openai"
    )
    assert policy.guard(
        "https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        capability="cloud_model",
        provider="google",
    )
    with pytest.raises(policy.PolicyViolation, match="is not the endpoint host"):
        policy.guard(
            "https://api.openai.com/v1/chat/completions",
            capability="cloud_model",
            provider="anthropic",
        )
    with pytest.raises(policy.PolicyViolation, match="declared provider"):
        policy.guard(
            "https://api.anthropic.com/v1/messages", capability="cloud_model", provider=""
        )
    with pytest.raises(policy.PolicyViolation, match="declared provider"):
        policy.guard(
            "https://evil.example/v1/messages", capability="cloud_model", provider="acme"
        )


def test_cloud_model_guard_still_refuses_billing_paths() -> None:
    with pytest.raises(policy.PolicyViolation, match="billing"):
        policy.guard(
            "https://api.anthropic.com/v1/billing/credits",
            capability="cloud_model",
            provider="anthropic",
        )


def test_every_other_capability_still_sees_the_metered_hosts_blocked() -> None:
    for url, capability in (
        ("https://api.anthropic.com/v1/messages", "model"),
        ("https://api.openai.com/v1/chat/completions", "image"),
        ("https://generativelanguage.googleapis.com/v1beta/models/x", "news"),
    ):
        with pytest.raises(policy.PolicyViolation, match="metered or billing-gated"):
            policy.guard(url, capability=capability)


def test_envelope_and_flags_are_the_owners_numbers_and_every_switch_stays_false() -> None:
    assert (policy.BUDGET_INR, policy.WARN_INR, policy.AUTOMATION_STOP_INR, policy.OWNER_RESERVE_INR) == (
        1000.0,
        640.0,
        800.0,
        200.0,
    )
    assert policy.FLAGS["AI_BUDGET_INR"] == 1000.0
    assert all(value is False for key, value in policy.FLAGS.items() if key != "AI_BUDGET_INR")
    report = policy.report()
    assert report["envelope"]["automation_stop_inr"] == 800.0
    assert report["envelope"]["owner_reserve_inr"] == 200.0
    assert report["cloud_model_hosts"]["anthropic"] == ["api.anthropic.com"]
    assert "api.openai.com" in report["blocked_hosts"]


def test_catalogue_declares_the_three_metered_routes_as_paid_and_valid() -> None:
    assert validate() == []
    metered = {spec.provider_id: spec for spec in CATALOGUE if spec.automation == "metered"}
    assert set(metered) == {"anthropic-cloud", "openai-cloud", "google-cloud"}
    for spec in metered.values():
        assert spec.cost_model == "paid"
        assert spec.capability == "cloud_model"
        assert spec.quota_documented


# -- the adapter: request shape, usage, typed errors, bounded retries -----------


def test_anthropic_request_shape_and_usage_parsing(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(
        FakeResponse(
            200,
            text=_anthropic_body('{"headline": "ok"}'),
            headers={"request-id": "req_anthropic_1"},
        )
    )
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key="sk-test-key", http=http)
    result = client.generate_json("Return JSON.", system="You are a test.", num_predict=64)

    call = http.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"]["x-api-key"] == "sk-test-key"
    assert call["headers"]["anthropic-version"] == "2023-06-01"
    assert call["json"]["model"] == MODEL
    assert call["json"]["max_tokens"] == 64
    assert call["json"]["system"] == "You are a test."
    assert call["json"]["messages"] == [{"role": "user", "content": "Return JSON."}]

    assert result.payload == {"headline": "ok"}
    assert result.metrics["prompt_tokens"] == 1000
    assert result.metrics["generated_tokens"] == 500
    assert result.metrics["cached_tokens"] == 100
    assert result.metrics["request_id"] == "req_anthropic_1"
    assert result.metrics["stop_reason"] == "end_turn"
    assert result.attempts == 1


def test_openai_request_shape_and_usage_parsing(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, provider="openai", model="gpt-6-luna")
    http = FakeHttp(
        FakeResponse(
            200,
            text=_openai_body('{"headline": "ok"}'),
            headers={"x-request-id": "req_openai_1"},
        )
    )
    client = CloudModelClient(
        settings, provider="openai", model="gpt-6-luna", api_key="sk-openai-test", http=http
    )
    result = client.generate_json("Return JSON.", system="You are a test.", num_predict=32)

    call = http.calls[0]
    assert call["url"] == "https://api.openai.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-openai-test"
    assert call["json"]["response_format"] == {"type": "json_object"}
    assert call["json"]["messages"][0] == {"role": "system", "content": "You are a test."}
    assert result.payload == {"headline": "ok"}
    assert result.metrics["prompt_tokens"] == 800
    assert result.metrics["generated_tokens"] == 200
    assert result.metrics["cached_tokens"] == 50
    assert result.metrics["request_id"] == "req_openai_1"


def test_google_request_shape_and_usage_parsing(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, provider="google", model="gemini-3.5-flash-lite")
    http = FakeHttp(FakeResponse(200, text=_google_body('{"headline": "ok"}')))
    client = CloudModelClient(
        settings,
        provider="google",
        model="gemini-3.5-flash-lite",
        api_key="goog-test-key",
        http=http,
    )
    result = client.generate_json("Return JSON.", system="You are a test.", num_predict=32)

    call = http.calls[0]
    assert call["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.5-flash-lite:generateContent"
    )
    assert call["headers"]["x-goog-api-key"] == "goog-test-key"
    assert call["json"]["systemInstruction"] == {"parts": [{"text": "You are a test."}]}
    assert call["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert result.payload == {"headline": "ok"}
    assert result.metrics["prompt_tokens"] == 700
    assert result.metrics["generated_tokens"] == 150
    assert result.metrics["cached_tokens"] == 20


def test_missing_credential_fails_before_any_http(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp()
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key=None, http=http)
    with pytest.raises(CloudAuthError, match="LEXBRIEF_CLOUD_CREDENTIAL"):
        client.generate_json("x", system="y", num_predict=8)
    assert http.calls == []


def test_a_base_url_override_cannot_redirect_the_key(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp()
    client = CloudModelClient(
        settings,
        provider="anthropic",
        model=MODEL,
        api_key="sk-test-key",
        http=http,
        base_url="https://evil.example",
    )
    with pytest.raises(policy.PolicyViolation):
        client.generate_json("x", system="y", num_predict=8)
    assert http.calls == []


def test_401_is_auth_error_and_is_not_retried(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(FakeResponse(401, text='{"error": "invalid x-api-key"}'))
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key="sk-secret-value", http=http)
    with pytest.raises(CloudAuthError) as caught:
        client.generate_json("x", system="y", num_predict=8)
    assert len(http.calls) == 1
    assert "sk-secret-value" not in str(caught.value)


def test_429_honours_retry_after_and_stops_at_the_retry_cap(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    slept: list[float] = []
    http = FakeHttp(
        FakeResponse(429, text="slow down", headers={"Retry-After": "2"}),
        FakeResponse(200, text=_anthropic_body('{"ok": true}')),
    )
    client = CloudModelClient(
        settings,
        provider="anthropic",
        model=MODEL,
        api_key="k",
        http=http,
        sleep=slept.append,
    )
    result = client.generate_json("x", system="y", num_predict=8, attempts=3)
    assert result.payload == {"ok": True}
    assert result.attempts == 2
    assert slept == [2.0]
    assert len(http.calls) == 2


def test_a_retry_after_longer_than_the_bound_refuses_instead_of_sleeping(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, LEXBRIEF_CLOUD_MAX_RETRY_WAIT="5")
    slept: list[float] = []
    http = FakeHttp(FakeResponse(429, text="slow down", headers={"Retry-After": "60"}))
    client = CloudModelClient(
        settings, provider="anthropic", model=MODEL, api_key="k", http=http, sleep=slept.append
    )
    with pytest.raises(CloudRateLimitError):
        client.generate_json("x", system="y", num_predict=8, attempts=3)
    assert slept == []
    assert len(http.calls) == 1


def test_malformed_json_is_retried_with_the_repair_instruction(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(
        FakeResponse(200, text=_anthropic_body("not json at all")),
        FakeResponse(200, text=_anthropic_body('{"ok": true}')),
    )
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key="k", http=http)
    result = client.generate_json("Return JSON.", system="y", num_predict=8, attempts=2)
    assert result.payload == {"ok": True}
    assert result.attempts == 2
    assert REPAIR_INSTRUCTION in http.calls[1]["json"]["messages"][0]["content"]


def test_a_timeout_is_not_retried_and_carries_no_billing_claim(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(requests.Timeout("read timed out"))
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key="k", http=http)
    with pytest.raises(CloudUnavailableError):
        client.generate_json("x", system="y", num_predict=8, attempts=3)
    assert len(http.calls) == 1, "a request that timed out after sending is never repeated"


def test_other_http_errors_are_typed(monkeypatch, tmp_path) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(FakeResponse(400, text="bad request"))
    client = CloudModelClient(settings, provider="anthropic", model=MODEL, api_key="k", http=http)
    with pytest.raises(CloudRequestError):
        client.generate_json("x", system="y", num_predict=8)


# -- the gateway: real cost rows and the hard stop ------------------------------


def _gateway(settings, conn, http):
    client = CloudModelClient(
        settings,
        provider=settings.model_provider,
        model=settings.cloud_model,
        api_key="sk-test-key",
        http=http,
    )
    gate = ModelGateway(settings, client=client, connection=conn)
    gate.registry.sync()
    return gate


def test_a_successful_cloud_call_writes_one_priced_ledger_row_and_matching_costs(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(FakeResponse(200, text=_anthropic_body('{"headline": "ok"}')))
    gate = _gateway(settings, conn, http)

    result = gate.generate(request())

    assert result.status == STATUS_OK
    assert result.payload == {"headline": "ok"}
    expected = expected_inr(1000, 500, 100)
    assert result.cost_inr == pytest.approx(expected)

    ledger = [dict(row) for row in conn.execute("SELECT * FROM budget_ledger")]
    assert len(ledger) == 1
    row = ledger[0]
    assert row["provider"] == "anthropic"
    assert row["model"] == MODEL
    assert (row["input_tokens"], row["output_tokens"], row["cached_tokens"]) == (1000, 500, 100)
    assert row["fx_rate"] == pytest.approx(FX)
    assert row["inr"] == pytest.approx(expected)
    assert row["workflow"] == "brief"
    assert row["parent_id"] == "evt_r1"

    runs = [dict(r) for r in conn.execute("SELECT * FROM agent_runs")]
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["model"] == MODEL
    assert runs[0]["cost_inr"] == pytest.approx(expected)
    assert (runs[0]["tokens_in"], runs[0]["tokens_out"]) == (1000, 500)

    calls = [dict(r) for r in conn.execute("SELECT * FROM provider_calls")]
    assert len(calls) == 1
    assert calls[0]["provider_id"] == "anthropic-cloud"
    assert calls[0]["capability"] == "cloud_model"
    assert calls[0]["status"] == "ok"
    assert calls[0]["cost_inr"] == pytest.approx(expected)

    status = gate.status()
    assert status["provider"] == "anthropic-cloud"
    assert status["metered"] is True
    assert status["model"] == MODEL
    assert status["cost_inr"] == pytest.approx(expected)
    payload = json.loads(as_json(gate))
    assert payload["budget_inr"] == 1000.0
    assert payload["status"]["cost_inr"] == pytest.approx(expected)
    assert len(http.calls) == 1
    assert http.calls[0]["url"].startswith("https://api.anthropic.com/")
    gate.close()


def test_the_warning_band_allows_the_call_and_marks_the_result(monkeypatch, tmp_path, conn) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    seed_spend(conn, 640.0)
    http = FakeHttp(FakeResponse(200, text=_anthropic_body('{"ok": true}')))
    gate = _gateway(settings, conn, http)

    result = gate.generate(request())

    assert result.status == STATUS_OK
    assert "warning band" in result.warning
    assert len(http.calls) == 1
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 2
    gate.close()


def test_the_hard_stop_refuses_before_dispatch_with_blk_budget_and_zero_http(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    seed_spend(conn, 799.99)
    http = FakeHttp()  # any call would raise AssertionError
    gate = _gateway(settings, conn, http)

    # A large output cap pushes the pre-call estimate over the ₹800 stop.
    result = gate.generate(request(num_predict=10_000))

    assert result.status == STATUS_REFUSED
    assert result.cause == CAUSE_BUDGET
    assert "BLOCKED_BUDGET" in result.error
    assert "800" in result.error
    assert http.calls == []
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 0
    run = dict(conn.execute("SELECT * FROM agent_runs ORDER BY agent_run_id DESC LIMIT 1").fetchone())
    assert run["status"] == "refused"
    assert run["cost_inr"] == 0.0
    assert "BLOCKED_BUDGET" in run["error"]
    gate.close()


def test_a_call_below_the_stop_with_room_is_still_allowed_at_seed_799(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    seed_spend(conn, 799.0)
    http = FakeHttp(FakeResponse(200, text=_anthropic_body('{"ok": true}', input_tokens=10, output_tokens=5, cached=0)))
    gate = _gateway(settings, conn, http)

    result = gate.generate(request(num_predict=8))

    assert result.status == STATUS_OK
    assert len(http.calls) == 1
    assert result.cost_inr > 0
    gate.close()


def test_the_owner_reserve_between_800_and_1000_is_not_spendable_by_automation(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    seed_spend(conn, 800.5)
    http = FakeHttp()
    gate = _gateway(settings, conn, http)

    result = gate.generate(request(num_predict=16))

    assert result.status == STATUS_REFUSED
    assert "BLOCKED_BUDGET" in result.error
    assert "owner reserve" in result.error
    assert http.calls == []
    gate.close()


def test_an_unpriced_model_is_refused_before_any_http(monkeypatch, tmp_path, conn) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, model="claude-not-priced-9")
    http = FakeHttp()
    gate = _gateway(settings, conn, http)

    result = gate.generate(request())

    assert result.status == STATUS_REFUSED
    assert "no price" in result.error
    assert http.calls == []
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0
    gate.close()


def test_a_missing_fx_rate_is_refused_before_any_http(monkeypatch, tmp_path, conn) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, fx=0.0)
    http = FakeHttp()
    gate = _gateway(settings, conn, http)

    result = gate.generate(request())

    assert result.status == STATUS_REFUSED
    assert "exchange rate" in result.error
    assert http.calls == []
    gate.close()


def test_a_missing_vault_credential_never_reaches_the_provider(monkeypatch, tmp_path, conn) -> None:
    settings = cloud_settings(monkeypatch, tmp_path, credential="")
    gate = ModelGateway(settings, connection=conn)  # production client, vault credential name unset
    gate.registry.sync()
    http = FakeHttp()
    gate._client._http = http

    result = gate.generate(request())

    assert result.status == STATUS_UNAVAILABLE
    assert result.cause == CAUSE_CREDENTIAL
    assert "LEXBRIEF_CLOUD_CREDENTIAL" in result.error
    assert http.calls == []
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 0
    gate.close()


def test_a_429_through_the_gateway_is_deferred_and_parks_the_job(monkeypatch, tmp_path, conn) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(
        FakeResponse(429, text="slow down", headers={"Retry-After": "60"}),
    )
    gate = _gateway(settings, conn, http)
    gate._client._sleep = lambda seconds: None

    result = gate.generate(request(attempts=2))

    assert result.status == "deferred"
    assert result.cause == "rate_limited"
    assert http.calls
    assert result.job_id, "a rate-limited request is parked for retry"
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0
    gate.close()


def test_a_timeout_after_sending_records_unavailable_and_no_ledger_row(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(requests.Timeout("read timed out"))
    gate = _gateway(settings, conn, http)

    result = gate.generate(request(attempts=2))

    assert result.status == STATUS_UNAVAILABLE
    assert result.cause == CAUSE_UNREACHABLE
    assert len(http.calls) == 1
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0
    calls = [dict(r) for r in conn.execute("SELECT * FROM provider_calls")]
    assert len(calls) == 1 and calls[0]["status"] == "unavailable"
    gate.close()


def test_malformed_output_through_the_gateway_still_bills_the_reported_usage(
    monkeypatch, tmp_path, conn
) -> None:
    settings = cloud_settings(monkeypatch, tmp_path)
    http = FakeHttp(
        FakeResponse(200, text=_anthropic_body("I am not JSON")),
        FakeResponse(200, text=_anthropic_body("Still not JSON")),
    )
    gate = _gateway(settings, conn, http)

    result = gate.generate(request(attempts=2))

    assert result.status == STATUS_INVALID
    assert result.attempts == 2
    assert result.metrics["prompt_tokens"] == 1000
    rows = [dict(r) for r in conn.execute("SELECT * FROM budget_ledger")]
    assert len(rows) == 1
    assert rows[0]["input_tokens"] == 1000
    assert rows[0]["output_tokens"] == 500
    run = dict(conn.execute("SELECT * FROM agent_runs ORDER BY agent_run_id DESC LIMIT 1").fetchone())
    assert run["status"] == "invalid"
    assert run["cost_inr"] == pytest.approx(expected_inr(1000, 500, 100))
    gate.close()


def test_a_fake_client_without_credential_still_runs_through_the_budget_gate(
    monkeypatch, tmp_path, conn
) -> None:
    """The gate is not optional for injected test doubles either."""

    class FakeClient:
        def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
            from lexbrief.ai.client import ModelResult

            return ModelResult(
                payload={"ok": True},
                raw='{"ok": true}',
                thinking="",
                metrics={"prompt_tokens": 10, "generated_tokens": 5, "cached_tokens": 0},
                attempts=1,
            )

    settings = cloud_settings(monkeypatch, tmp_path)
    seed_spend(conn, 799.999)
    gate = ModelGateway(settings, client=FakeClient(), connection=conn)
    gate.registry.sync()
    result = gate.generate(request(num_predict=1000))
    assert result.status == STATUS_REFUSED
    assert "BLOCKED_BUDGET" in result.error
    gate.close()


def test_the_default_local_configuration_is_untouched_and_zero_cost(monkeypatch, tmp_path, conn) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    settings = Settings.from_env()
    gate = ModelGateway(settings, connection=conn)
    assert gate.vendor == "ollama"
    assert gate.metered is False
    assert gate.provider_id == "ollama"
    assert gate.status()["provider"] == "ollama"
    assert gate.status()["metered"] is False
    gate.close()


# -- registry and config --------------------------------------------------------


def test_record_call_accepts_a_cost_only_for_the_metered_cloud_route(conn) -> None:
    registry = ProviderRegistry(conn)
    registry.sync()
    registry.record_call(CallOutcome("anthropic-cloud", "ok", cost_inr=1.25, capability="cloud_model"))
    row = conn.execute(
        "SELECT cost_inr FROM provider_calls WHERE provider_id = 'anthropic-cloud' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    assert float(row[0]) == pytest.approx(1.25)
    with pytest.raises(policy.PolicyViolation):
        registry.record_call(CallOutcome("openai-cloud", "ok", cost_inr=-0.01))
    with pytest.raises(policy.PolicyViolation):
        registry.record_call(CallOutcome("ollama", "ok", cost_inr=0.01))
    assert registry.summary()["budget_inr"] == 1000.0


def test_cloud_settings_default_off_and_parse_from_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    default = Settings.from_env()
    assert default.model_provider == "ollama"
    assert default.cloud_model == ""
    assert default.cloud_base_url == ""
    assert default.fx_inr_per_usd == 0.0
    assert default.cloud_credential == ""
    assert default.cloud_timeout_seconds == 120.0
    assert default.cloud_max_retries == 2
    assert default.cloud_max_retry_wait_seconds == 30.0
    data = default.as_dict()
    for key in (
        "model_provider",
        "cloud_model",
        "cloud_base_url",
        "fx_inr_per_usd",
        "cloud_credential",
        "cloud_timeout_seconds",
        "cloud_max_retries",
        "cloud_max_retry_wait_seconds",
    ):
        assert key in data

    configured = cloud_settings(
        monkeypatch,
        tmp_path,
        provider="OpenAI",
        model="gpt-6-luna",
        fx="88.5",
        LEXBRIEF_CLOUD_BASE_URL="https://api.openai.com/",
        LEXBRIEF_CLOUD_TIMEOUT="30",
        LEXBRIEF_CLOUD_MAX_RETRIES="4",
        LEXBRIEF_CLOUD_MAX_RETRY_WAIT="12.5",
    )
    assert configured.model_provider == "openai"
    assert configured.cloud_model == "gpt-6-luna"
    assert configured.cloud_base_url == "https://api.openai.com"
    assert configured.fx_inr_per_usd == 88.5
    assert configured.cloud_timeout_seconds == 30.0
    assert configured.cloud_max_retries == 4
    assert configured.cloud_max_retry_wait_seconds == 12.5
