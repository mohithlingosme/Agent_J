"""Ollama transport for the fixed ``deepseek-r1:latest`` model.

Three guard rails live here because every caller needs them:

* a hard free-RAM check before each request (the 8 GB target cannot spare a spike),
  and one bounded chance to pass it by asking the resident model to leave;
* one model call at a time, enforced by a process-wide lock;
* forced JSON output with one repair attempt and a typed failure that still carries
  the raw text for the run log;
* a :func:`lexbrief.policy.guard` call on every endpoint, so inference can only ever
  reach a loopback Ollama and never a metered provider.

The HTTP shape follows the Phase 0 benchmark: ``/api/generate`` with streaming,
``format: "json"`` and explicit ``num_ctx`` / ``num_predict`` options.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import requests

from lexbrief import policy
from lexbrief.ai.prompts import REPAIR_INSTRUCTION
from lexbrief.config import Settings
from lexbrief.sysinfo import system_memory

_MODEL_CALL_LOCK = threading.Lock()

# Once the model is resident, its weights already account for the drop in free
# RAM; only a small inference headroom is needed. The configured floor
# (LEXBRIEF_MIN_FREE_RAM_MB) guards the load that happens on a cold call.
RESIDENT_MIN_FREE_MB = 256

# The resident model is the only thing this client ever releases on its own
# initiative, because it is the only cause of a refusal the client can remove: a
# call blocked under the inference headroom is blocked by weights its *previous*
# call left behind, and this box has 5 GB free once they go. Bounded on purpose —
# one release, one re-read, one re-decision — so a stuck server costs seconds
# rather than the pass. #123, measured on the 17:52:52Z and 19:52:52Z passes.
RELEASE_WAIT_SECONDS = 10.0
RELEASE_POLL_SECONDS = 0.5


class OllamaError(RuntimeError):
    """Base class for every model-layer failure."""


class OllamaUnavailable(OllamaError):
    """The Ollama server could not be reached."""


class OllamaModelMissing(OllamaError):
    """The server is reachable but the fixed model is not installed."""


class InsufficientMemory(OllamaError):
    """Free RAM is below the configured floor; no request was sent."""


class InvalidModelOutput(OllamaError):
    """The model answered, but not with a JSON object."""

    def __init__(self, message: str, *, raw: str = "", thinking: str = "") -> None:
        super().__init__(message)
        self.raw = raw
        self.thinking = thinking


class _Response(Protocol):
    status_code: int
    text: str

    def iter_lines(self) -> Any: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class ModelResult:
    payload: dict[str, Any]
    raw: str
    thinking: str
    metrics: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1
    available_mb: float | None = None


def parse_json_object(raw: str) -> dict[str, Any]:
    """Accept a bare object, a fenced block, or an object surrounded by prose."""
    text = (raw or "").strip().lstrip("\ufeff")
    if not text:
        raise InvalidModelOutput("model returned an empty response", raw=raw)
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise InvalidModelOutput("model response contained no JSON object", raw=raw)
        try:
            parsed = json.loads(text[start : end + 1])
        except ValueError as exc:
            raise InvalidModelOutput(f"model JSON did not parse: {exc}", raw=raw) from exc
    if not isinstance(parsed, dict):
        raise InvalidModelOutput("model JSON was not an object", raw=raw)
    return parsed


def server_status(
    base_url: str, model: str, *, timeout: float = 5.0
) -> dict[str, Any]:
    """Reachability and model-presence check; contacts nothing local except Ollama."""
    base = (base_url or "").rstrip("/")
    policy.guard(f"{base}/api/tags", capability="model", provider="ollama")
    status: dict[str, Any] = {
        "base_url": base,
        "model": model,
        "reachable": False,
        "version": None,
        "installed_models": [],
        "model_installed": False,
        "error": None,
    }
    try:
        response = requests.get(f"{base}/api/tags", timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        status["error"] = f"{type(exc).__name__}: {exc}"
        return status

    models = payload.get("models") if isinstance(payload, dict) else None
    installed = [
        str(entry.get("name") or entry.get("model"))
        for entry in models or []
        if isinstance(entry, dict) and (entry.get("name") or entry.get("model"))
    ]
    status["installed_models"] = installed
    status["model_installed"] = model in installed
    status["reachable"] = True
    try:
        version = requests.get(f"{base}/api/version", timeout=timeout)
        if version.status_code == 200:
            status["version"] = version.json().get("version")
    except (requests.RequestException, ValueError):
        pass
    return status


def _metrics(final: dict[str, Any], wall_seconds: float, available_mb: float | None) -> dict[str, Any]:
    eval_count = int(final.get("eval_count") or 0)
    eval_duration = int(final.get("eval_duration") or 0)
    per_second = eval_count / (eval_duration / 1e9) if eval_count and eval_duration else None
    return {
        "load_seconds": round(int(final.get("load_duration") or 0) / 1e9, 3),
        "prompt_eval_seconds": round(int(final.get("prompt_eval_duration") or 0) / 1e9, 3),
        "eval_seconds": round(eval_duration / 1e9, 3),
        "total_seconds": round(int(final.get("total_duration") or 0) / 1e9, 3),
        "wall_seconds": round(wall_seconds, 3),
        "prompt_tokens": int(final.get("prompt_eval_count") or 0),
        "generated_tokens": eval_count,
        "tokens_per_second": round(per_second, 3) if per_second is not None else None,
        "done_reason": final.get("done_reason"),
        "available_mb": available_mb,
        "ram_floor_mb": None,
    }


class OllamaClient:
    """Sequential, RAM-gated JSON generation against the fixed model."""

    def __init__(
        self,
        settings: Settings,
        *,
        http: Any | None = None,
        memory_probe: Callable[[], dict[str, Any]] = system_memory,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self._http = http or requests
        self._memory_probe = memory_probe
        self._sleep = sleep
        self._warm = False
        self._last_floor: int | None = None
        self._last_release: dict[str, Any] | None = None

    def status(self) -> dict[str, Any]:
        return server_status(
            self.settings.ollama_base_url,
            self.settings.model,
            timeout=min(10.0, self.settings.ollama_timeout_seconds),
        )

    def ensure_ready(self) -> dict[str, Any]:
        status = self.status()
        if not status["reachable"]:
            raise OllamaUnavailable(
                f"Ollama is not reachable at {self.settings.ollama_base_url}: "
                f"{status['error']}"
            )
        if not status["model_installed"]:
            raise OllamaModelMissing(
                f"{self.settings.model} is not installed; run "
                f"`ollama pull {self.settings.model}`"
            )
        return status

    def _model_resident(self) -> bool:
        """True when Ollama already holds the fixed model in memory."""
        if self._warm:
            return True
        return self._resident_on_server()

    def _resident_on_server(self) -> bool:
        """What ``/api/ps`` says right now, ignoring this client's own ``_warm`` flag.

        The distinction is what makes a release checkable: ``_warm`` is the memory of
        having just called, and after a release it has to be the server that answers.
        """
        get = getattr(self._http, "get", None)
        if not callable(get):
            return False
        base = self.settings.ollama_base_url.rstrip("/")
        try:
            response = get(
                f"{base}/api/ps",
                timeout=min(5.0, self.settings.ollama_timeout_seconds),
            )
            if getattr(response, "status_code", 200) >= 400:
                return False
            payload = response.json()
        except (requests.RequestException, ValueError):
            return False
        models = payload.get("models") if isinstance(payload, dict) else None
        return any(
            isinstance(entry, dict)
            and self.settings.model in (entry.get("name"), entry.get("model"))
            for entry in models or []
        )

    def _release_model(self) -> dict[str, Any]:
        """Ask Ollama to drop the resident model, then wait for ``/api/ps`` to agree.

        Best effort, like :func:`lexbrief.bench.unload_model`, whose request shape this
        copies: a ``keep_alive: 0`` generate. It is still a request to the model server,
        so it is made under the same one-call-at-a-time lock as a real call, and the
        acquisition is bounded — a release that has to queue behind another call is not
        worth waiting for, because that call is about to change the answer. Nothing here
        counts an unconfirmed release as a success; the caller defers with that fact in
        its reason.
        """
        attempt: dict[str, Any] = {"released": False, "waited_seconds": 0.0, "error": ""}
        self._warm = False
        post = getattr(self._http, "post", None)
        if not callable(post):
            attempt["error"] = "the transport cannot post a release"
            return attempt
        if not _MODEL_CALL_LOCK.acquire(timeout=RELEASE_WAIT_SECONDS):
            attempt["error"] = "another model call holds the lock, so the model stays put"
            return attempt
        try:
            base = self.settings.ollama_base_url.rstrip("/")
            started = time.perf_counter()
            try:
                policy.guard(
                    f"{base}/api/generate",
                    capability="model",
                    provider="ollama",
                )
                response = post(
                    f"{base}/api/generate",
                    json={"model": self.settings.model, "keep_alive": 0},
                    timeout=(5.0, min(30.0, self.settings.ollama_timeout_seconds)),
                )
                status = getattr(response, "status_code", 599)
                if status >= 400:
                    attempt["error"] = f"the release request returned HTTP {status}"
                    attempt["waited_seconds"] = round(time.perf_counter() - started, 3)
                    return attempt
            except (requests.RequestException, policy.PolicyViolation) as exc:
                attempt["error"] = f"the release request failed: {exc}"
                attempt["waited_seconds"] = round(time.perf_counter() - started, 3)
                return attempt

            waited = 0.0
            released = not self._resident_on_server()
            while not released and waited < RELEASE_WAIT_SECONDS:
                self._sleep(RELEASE_POLL_SECONDS)
                waited = round(waited + RELEASE_POLL_SECONDS, 3)
                released = not self._resident_on_server()
            attempt["released"] = released
            attempt["waited_seconds"] = waited
            return attempt
        finally:
            _MODEL_CALL_LOCK.release()

    def check_memory(self, *, may_release: bool = False) -> float | None:
        """Gate a model call on free RAM, and return the reading that cleared it.

        ``may_release`` is the difference between *asking* whether a call could run
        and *making* one. The orchestrator's pre-flight leaves it off and stays a
        pure read; :meth:`generate_json` turns it on, because there the model holding
        the RAM is the same model the next call is about to load. Only a call that is
        already resident — so already counted, and already the reason for the small
        floor — is ever released.
        """
        self._last_release = None
        try:
            memory = self._memory_probe()
        except OSError:
            return None
        available = memory.get("available_mb") if isinstance(memory, dict) else None
        if available is None:
            self._last_floor = None
            return None
        resident = self._model_resident()
        floor = (
            RESIDENT_MIN_FREE_MB
            if resident
            else self.settings.min_free_ram_mb
        )
        self._last_floor = floor
        if available >= floor:
            return float(available)
        if may_release and resident and floor == RESIDENT_MIN_FREE_MB:
            recovered = self._recover_by_releasing(float(available))
            if recovered is not None:
                return recovered
        raise InsufficientMemory(self._short_message(floor, available))

    def _recover_by_releasing(self, before: float) -> float | None:
        """Release the model and re-decide once. The RAM reading on success, else ``None``."""
        attempt = self._release_model()
        self._last_release = attempt
        attempt["before_mb"] = before
        if attempt.get("error") or not attempt.get("released"):
            return None
        try:
            memory = self._memory_probe()
        except OSError:
            attempt["error"] = "the model left but free memory could not be read again"
            return None
        after = memory.get("available_mb") if isinstance(memory, dict) else None
        if after is None:
            attempt["error"] = "the model left but the recheck returned no figure"
            return None
        after = float(after)
        attempt["after_mb"] = after
        # The weights are gone, so what governs the call is no longer the inference
        # headroom but the load floor the cold path has always paid.
        attempt["floor"] = self.settings.min_free_ram_mb
        if after < self.settings.min_free_ram_mb:
            return None
        self._last_floor = self.settings.min_free_ram_mb
        return after

    def _short_message(self, floor: int, available: float) -> str:
        head = (
            f"only {available} MB free, below the {floor} MB "
            f"{'inference headroom' if floor == RESIDENT_MIN_FREE_MB else 'load floor'}"
        )
        tail = (
            "; close other applications or raise LEXBRIEF_MIN_FREE_RAM_MB "
            "only if you accept the risk"
        )
        attempt = self._last_release
        if not attempt:
            return f"{head}{tail}"
        if attempt.get("error"):
            return f"{head}, {attempt['error']}{tail}"
        if not attempt.get("released"):
            return (
                f"{head}, and the resident model was still in memory "
                f"{attempt['waited_seconds']} s after a release request{tail}"
            )
        return (
            f"{head}; releasing it left {attempt['after_mb']} MB free against the "
            f"{attempt['floor']} MB load floor{tail}"
        )

    def generate_json(
        self,
        prompt: str,
        *,
        system: str,
        num_predict: int,
        attempts: int = 2,
        **labels: Any,
    ) -> ModelResult:
        """Ask the model for one JSON object.

        ``labels`` accepts the ledger fields the gateway uses — ``stage``, ``agent``,
        ``item_id``, ``brief_id``, ``prompt_version`` — and is ignored here. A
        transport cannot record what it does not know, so accepting the same shape
        means a call site can label its work whether it holds the gateway, a fake in
        a test, or this client directly.
        """
        last_error: InvalidModelOutput | None = None
        last_raw = ""
        last_thinking = ""
        for attempt in range(1, max(1, attempts) + 1):
            available = self.check_memory(may_release=True)
            release = dict(self._last_release) if self._last_release else None
            request_prompt = prompt if attempt == 1 else f"{prompt}\n\n{REPAIR_INSTRUCTION}"
            raw, thinking, metrics = self._call(
                request_prompt,
                system=system,
                num_predict=num_predict,
                available_mb=available,
            )
            self._warm = True
            metrics["ram_floor_mb"] = self._last_floor
            if release and release.get("released"):
                # The ledger is the only place a pass can later show that it paid a
                # reload to keep an event, rather than losing it to a deferral.
                metrics["model_released_for_ram"] = release
            try:
                payload = parse_json_object(raw)
            except InvalidModelOutput as exc:
                last_error = exc
                last_raw, last_thinking = raw, thinking
                continue
            return ModelResult(
                payload=payload,
                raw=raw,
                thinking=thinking,
                metrics=metrics,
                attempts=attempt,
                available_mb=available,
            )
        assert last_error is not None
        raise InvalidModelOutput(
            f"{last_error} (after {max(1, attempts)} attempt(s))",
            raw=last_raw,
            thinking=last_thinking,
        )

    def _call(
        self,
        prompt: str,
        *,
        system: str,
        num_predict: int,
        available_mb: float | None,
    ) -> tuple[str, str, dict[str, Any]]:
        payload = {
            "model": self.settings.model,
            "prompt": prompt,
            "system": system,
            "stream": True,
            "format": "json",
            # The prompts are deliberately lean: verbose instructions make this
            # R1 build emit inline reasoning, which the JSON grammar collapses
            # to "{}" when thinking is disabled.
            "think": False,
            "options": {
                "num_ctx": self.settings.ollama_max_ctx,
                "num_predict": max(1, int(num_predict)),
                "temperature": self.settings.ollama_temperature,
            },
            "keep_alive": self.settings.ollama_keep_alive,
        }
        started = time.perf_counter()
        with _MODEL_CALL_LOCK:
            try:
                policy.guard(
                    f"{self.settings.ollama_base_url}/api/generate",
                    capability="model",
                    provider="ollama",
                )
                response = self._http.post(
                    f"{self.settings.ollama_base_url}/api/generate",
                    json=payload,
                    stream=True,
                    timeout=(10.0, self.settings.ollama_timeout_seconds),
                )
            except requests.RequestException as exc:
                raise OllamaUnavailable(f"Ollama request failed: {exc}") from exc

            try:
                if response.status_code >= 400:
                    body = (response.text or "")[:1200]
                    if response.status_code == 404 or "not found" in body.lower():
                        raise OllamaModelMissing(
                            f"{self.settings.model} is not installed: {body}"
                        )
                    raise OllamaError(
                        f"Ollama HTTP {response.status_code}: {body}"
                    )

                content: list[str] = []
                thinking: list[str] = []
                final: dict[str, Any] = {}
                for line in response.iter_lines():
                    if not line:
                        continue
                    if isinstance(line, bytes):
                        line = line.decode("utf-8", errors="replace")
                    try:
                        chunk = json.loads(line)
                    except ValueError as exc:
                        raise OllamaError(f"Ollama stream returned non-JSON: {exc}") from exc
                    if chunk.get("error"):
                        raise OllamaError(str(chunk["error"]))
                    delta = chunk.get("response")
                    if isinstance(delta, str):
                        content.append(delta)
                    delta = chunk.get("thinking")
                    if isinstance(delta, str):
                        thinking.append(delta)
                    if chunk.get("done"):
                        final = chunk
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()

        if not final:
            raise OllamaError("Ollama stream ended without a final metrics chunk")
        wall = time.perf_counter() - started
        return (
            "".join(content),
            "".join(thinking),
            _metrics(final, wall, available_mb),
        )
