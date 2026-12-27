"""Metered cloud model transport behind the gateway (LXB-ENG-SPEC-001 §16, R1).

This module is the only place that speaks to a paid language-model endpoint. It is
deliberately small and assumes nothing:

* **The guard runs first.** Every request calls :func:`lexbrief.policy.guard` with
  capability ``cloud_model`` and the provider key, which admits only that provider's
  own host. Nothing here can reach a second vendor, and there is no fallback branch.
* **The key is never stored here.** The credential is resolved through a callable the
  gateway supplies — in production that reads the DPAPI vault — and is placed only in
  a request header. It is never included in an exception message, a metric or a log.
* **Typed errors.** Auth failures, rate limits (with Retry-After), unreachable hosts
  and other HTTP errors are separate classes so the gateway can map them to honest
  statuses instead of retrying blindly.
* **Bounded retries.** Only a 429 is retried, after the provider's own Retry-After
  (clamped to ``cloud_max_retry_wait_seconds``) and never past the retry cap. A
  timeout after the request was sent is *not* retried: the provider may already have
  billed and answered, so retrying would duplicate a charge and a result. Malformed
  JSON is re-asked once per remaining attempt with the existing repair instruction.
* **Usage is reported, not guessed.** The client returns token counts and request
  ids in ``ModelResult.metrics``; pricing and the ledger belong to the gateway, which
  reads ``model_prices`` and writes ``budget_ledger`` via :mod:`lexbrief.budget`.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

import requests

from lexbrief import policy
from lexbrief.ai.client import InvalidModelOutput, ModelResult, parse_json_object
from lexbrief.ai.prompts import REPAIR_INSTRUCTION
from lexbrief.config import Settings

#: Documented base URLs for the three shortlisted providers. Overridable through
#: ``LEXBRIEF_CLOUD_BASE_URL``, but ``policy.guard`` still requires the host to match
#: the provider's declared host, so an override cannot redirect a key elsewhere.
DEFAULT_BASE_URLS: dict[str, str] = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
    "google": "https://generativelanguage.googleapis.com",
}

ANTHROPIC_VERSION = "2023-06-01"


class CloudError(RuntimeError):
    """Base class for every metered model-layer failure."""


class CloudAuthError(CloudError):
    """No credential, or the provider refused it (401/403). Never retried."""


class CloudRateLimitError(CloudError):
    """HTTP 429. Carries the provider's Retry-After delay when it sent one."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class CloudUnavailableError(CloudError):
    """The host was unreachable, timed out, or answered 5xx."""


class CloudRequestError(CloudError):
    """Any other non-2xx answer (bad request, 404, ...)."""


def _retry_after(headers: Any) -> float | None:
    """Read Retry-After as seconds when it is numeric; ignore an HTTP-date we can't trust."""
    value = None
    try:
        value = headers.get("Retry-After") or headers.get("retry-after")
    except AttributeError:
        value = None
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    return max(0.0, seconds)


def _header(headers: Any, name: str) -> str:
    try:
        return str(headers.get(name) or headers.get(name.lower()) or "")
    except AttributeError:
        return ""


class CloudModelClient:
    """One provider, one model, JSON out. The gateway owns pricing and the ledger."""

    def __init__(
        self,
        settings: Settings,
        *,
        provider: str = "",
        model: str = "",
        api_key: str | Callable[[], str] | None = None,
        http: Any | None = None,
        base_url: str = "",
        sleep: Callable[[float], None] = time.sleep,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.settings = settings
        self.vendor = str(provider or settings.model_provider or "").strip().lower()
        if self.vendor not in policy.CLOUD_MODEL_HOSTS:
            raise CloudError(
                f"unknown cloud model provider {self.vendor!r}; expected one of "
                f"{sorted(policy.CLOUD_MODEL_HOSTS)}"
            )
        self.model = str(model or settings.cloud_model or "").strip()
        self._api_key = api_key
        self._http = http or requests
        self._sleep = sleep
        self._timer = timer
        self.base_url = (
            str(base_url or settings.cloud_base_url or DEFAULT_BASE_URLS[self.vendor])
            .strip()
            .rstrip("/")
        )

    # -- configuration -------------------------------------------------------

    def credential(self) -> str:
        """Resolve the API key now. Never logged, never returned in an error."""
        key: Any = self._api_key
        if callable(key):
            key = key()
        if not key:
            raise CloudAuthError(
                f"no API key for {self.vendor}: store it in the DPAPI vault and set "
                "LEXBRIEF_CLOUD_CREDENTIAL to its name"
            )
        return str(key)

    def endpoint(self) -> str:
        if self.vendor == "anthropic":
            return f"{self.base_url}/v1/messages"
        if self.vendor == "openai":
            return f"{self.base_url}/v1/chat/completions"
        return f"{self.base_url}/v1beta/models/{self.model}:generateContent"

    def _headers(self, key: str) -> dict[str, str]:
        if self.vendor == "anthropic":
            return {
                "x-api-key": key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            }
        if self.vendor == "openai":
            return {
                "Authorization": f"Bearer {key}",
                "content-type": "application/json",
            }
        return {"x-goog-api-key": key, "content-type": "application/json"}

    def _body(self, prompt: str, system: str, num_predict: int) -> dict[str, Any]:
        limit = max(1, int(num_predict))
        if self.vendor == "anthropic":
            return {
                "model": self.model,
                "max_tokens": limit,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            }
        if self.vendor == "openai":
            return {
                "model": self.model,
                "max_tokens": limit,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
            }
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": limit,
                "responseMimeType": "application/json",
            },
        }

    # -- response parsing ----------------------------------------------------

    def _extract(self, data: dict[str, Any], headers: Any) -> tuple[str, dict[str, Any]]:
        """Text and usage from one provider's JSON envelope."""
        if self.vendor == "anthropic":
            blocks = data.get("content") or []
            text = "".join(
                str(block.get("text") or "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            usage = data.get("usage") or {}
            request_id = _header(headers, "request-id") or str(data.get("id") or "")
            metrics = {
                "prompt_tokens": int(usage.get("input_tokens") or 0),
                "generated_tokens": int(usage.get("output_tokens") or 0),
                "cached_tokens": int(usage.get("cache_read_input_tokens") or 0),
                "request_id": request_id,
                "stop_reason": str(data.get("stop_reason") or ""),
            }
            return text, metrics
        if self.vendor == "openai":
            choices = data.get("choices") or []
            first = choices[0] if choices and isinstance(choices[0], dict) else {}
            message = first.get("message") or {}
            text = str(message.get("content") or "")
            usage = data.get("usage") or {}
            details = usage.get("prompt_tokens_details") or {}
            request_id = _header(headers, "x-request-id") or str(data.get("id") or "")
            metrics = {
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "generated_tokens": int(usage.get("completion_tokens") or 0),
                "cached_tokens": int(details.get("cached_tokens") or 0),
                "request_id": request_id,
                "stop_reason": str(first.get("finish_reason") or ""),
            }
            return text, metrics
        candidates = data.get("candidates") or []
        first = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
        content = first.get("content") or {}
        parts = content.get("parts") or []
        text = "".join(
            str(part.get("text") or "") for part in parts if isinstance(part, dict)
        )
        usage = data.get("usageMetadata") or {}
        request_id = str(data.get("responseId") or data.get("id") or "")
        metrics = {
            "prompt_tokens": int(usage.get("promptTokenCount") or 0),
            "generated_tokens": int(usage.get("candidatesTokenCount") or 0),
            "cached_tokens": int(usage.get("cachedContentTokenCount") or 0),
            "request_id": request_id,
            "stop_reason": str(first.get("finishReason") or ""),
        }
        return text, metrics

    # -- transport -----------------------------------------------------------

    def _post(self, prompt: str, system: str, num_predict: int, key: str) -> tuple[Any, str]:
        url = self.endpoint()
        policy.guard(url, capability="cloud_model", provider=self.vendor)
        try:
            response = self._http.post(
                url,
                json=self._body(prompt, system, num_predict),
                headers=self._headers(key),
                timeout=(10.0, float(self.settings.cloud_timeout_seconds)),
            )
        except requests.RequestException as exc:
            # A timeout here is ambiguous: the provider may have processed the request.
            # Retrying would duplicate a charge, so it is surfaced, not retried.
            raise CloudUnavailableError(f"{self.vendor} request failed: {exc}") from exc
        except OSError as exc:
            raise CloudUnavailableError(f"{self.vendor} request failed: {exc}") from exc
        status = int(getattr(response, "status_code", 0) or 0)
        body = str(getattr(response, "text", "") or "")
        if status >= 400:
            snippet = body[:400]
            if status in (401, 403):
                raise CloudAuthError(
                    f"{self.vendor} refused the credential (HTTP {status}): {snippet}"
                )
            if status == 429:
                raise CloudRateLimitError(
                    f"{self.vendor} rate-limited the request (HTTP 429): {snippet}",
                    retry_after=_retry_after(getattr(response, "headers", None)),
                )
            if status >= 500:
                raise CloudUnavailableError(
                    f"{self.vendor} answered HTTP {status}: {snippet}"
                )
            raise CloudRequestError(f"{self.vendor} answered HTTP {status}: {snippet}")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise CloudRequestError(
                f"{self.vendor} returned a non-JSON response: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise CloudRequestError(f"{self.vendor} returned a non-object response")
        return data, getattr(response, "headers", {})

    # -- public surface — same shape as OllamaClient.generate_json -----------

    def status(self) -> dict[str, Any]:
        """A reader, never a prober: the vault and the ledger answer, not a socket."""
        try:
            self.credential()
            has_key = True
        except CloudError:
            has_key = False
        return {
            "provider": self.vendor,
            "model": self.model,
            "endpoint": self.endpoint(),
            "credential_configured": has_key,
            "metered": True,
        }

    def generate_json(
        self,
        prompt: str,
        *,
        system: str,
        num_predict: int,
        attempts: int = 2,
        **labels: Any,
    ) -> ModelResult:
        """Ask the cloud model for one JSON object within bounded retries."""
        total = max(1, min(int(attempts), 1 + int(self.settings.cloud_max_retries)))
        max_wait = max(0.0, float(self.settings.cloud_max_retry_wait_seconds))
        key = self.credential()
        started = self._timer()
        last_text = ""
        last_metrics: dict[str, Any] = {}
        attempt = 0
        while attempt < total:
            attempt += 1
            request_prompt = prompt if attempt == 1 else f"{prompt}\n\n{REPAIR_INSTRUCTION}"
            try:
                data, headers = self._post(request_prompt, system, num_predict, key)
            except CloudRateLimitError as exc:
                delay = exc.retry_after
                if attempt < total and delay is not None and delay <= max_wait:
                    self._sleep(delay)
                    continue
                raise
            text, metrics = self._extract(data, headers)
            metrics["attempts"] = attempt
            metrics["wall_seconds"] = max(0.0, self._timer() - started)
            last_text, last_metrics = text, metrics
            try:
                payload = parse_json_object(text)
            except InvalidModelOutput as exc:
                if attempt < total:
                    continue
                error = InvalidModelOutput(
                    f"{exc} (after {attempt} attempt(s))", raw=text, thinking=""
                )
                # Carry the usage so the gateway can still bill what the provider did.
                error.metrics = dict(metrics)  # type: ignore[attr-defined]
                raise error from None
            return ModelResult(
                payload=payload,
                raw=text,
                thinking="",
                metrics=metrics,
                attempts=attempt,
                available_mb=None,
            )
        error = InvalidModelOutput("cloud model returned no JSON object", raw=last_text)
        error.metrics = dict(last_metrics)  # type: ignore[attr-defined]
        raise error
