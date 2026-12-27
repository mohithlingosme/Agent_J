"""The single entry point for local inference.

Before this module, anything that wanted the model called ``OllamaClient`` directly.
Seven call sites did that, each with its own retry shape, and none of them left a
record: a run that died mid-generation produced no row saying it had been tried, and
nothing proved the one-call-at-a-time rule beyond a lock inside the client.

The gateway keeps the same transport (:class:`lexbrief.ai.client.OllamaClient` is
still what speaks HTTP) and adds the five things the platform brief requires:

1. **The provider gate first.** If the registry has not seen Ollama answer, or free
   RAM is below the floor, the request is *deferred* — a status, not an exception,
   and never a reroute to something that costs money.
2. **A queue that survives a crash.** :meth:`ModelGateway.enqueue` writes a ``jobs``
   row before any inference starts, so a killed process leaves the prompt behind and
   :meth:`ModelGateway.drain` picks it up next time.
3. **One call at a time, from request to parse.** The client's lock only covers the
   HTTP stream; this gate is held across the whole attempt loop, so a second caller
   waits instead of interleaving with the first. The gate is per-process — across
   processes the existing ``data/logs/ai/generate.lock`` file lock is what serialises
   model jobs, and the call sites keep acquiring it. The gateway deliberately does not
   acquire it here: :func:`lexbrief.locks.acquire` is not reentrant, and the
   orchestrator already holds that lock for the whole brief stage, so asking again
   would turn a working pipeline into a self-refusal.
4. **The ledger.** Every attempt that reached the provider writes an ``agent_runs`` row and
   a ``provider_calls`` row, with tokens and wall seconds measured from the call. On the default
   local route the cost is ₹0 and :func:`lexbrief.policy.assert_free` still refuses anything else.
   When ``LEXBRIEF_MODEL_PROVIDER`` names a metered provider (spec §16), the gateway prices the
   call from ``model_prices``, refuses before dispatch when the monthly ledger would reach the
   automation stop (``BLOCKED_BUDGET``), and records the real cost in ``agent_runs``,
   ``provider_calls`` and ``budget_ledger``. A request the gate refused to send writes the run
   only: ``provider_calls`` is the record of what the provider last did, and inventing an entry
   there is how one deferral became permanent.
5. **Counted repair.** The transport already retries a malformed reply once; what the
   gateway adds is that the retry count is *stored* — ``agent_runs.attempts`` and
   ``agent_runs.repairs`` — so "the model failed twice then worked" is visible in the
   ledger instead of being invisible.

Nothing here changes what the model is asked or how the answer is parsed.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from lexbrief import budget, policy
from lexbrief.ai.client import (
    InvalidModelOutput,
    ModelResult,
    OllamaClient,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
    InsufficientMemory,
)
from lexbrief.ai.cloud import (
    CloudAuthError,
    CloudError,
    CloudModelClient,
    CloudRateLimitError,
    CloudRequestError,
    CloudUnavailableError,
)
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.providers.catalogue import spec_for
from lexbrief.providers.registry import (
    DEFERRED,
    ERROR,
    OK,
    REFUSED,
    CallOutcome,
    ProviderDeferred,
    ProviderManual,
    ProviderRegistry,
    ProviderUnsupported,
    UNAVAILABLE,
)
from lexbrief.runlog import append_log
from lexbrief.sysinfo import utc_now

#: The registry id of the only inference route this gateway may use.
MODEL_PROVIDER = "ollama"

#: How long a second caller waits for the gate before its request is parked.
#: The pipeline is sequential, so this only matters when a panel job overlaps a
#: scheduled run — and then waiting is correct, because the alternative is two
#: models resident on an 8 GB laptop.
QUEUE_WAIT_SECONDS = 4 * 3600.0

#: Job kinds the gateway owns. Kept as a prefix so the panel can filter.
JOB_KIND_PREFIX = "model."

#: Prefix of a parked request's deterministic job id. Same request, same id, so the
#: queue is a list of things to do rather than a log of things that could not be done.
QUEUE_JOB_PREFIX = "job_model_"


def queue_job_id(request: "ModelRequest") -> str:
    """A stable id for one request, so re-parking it updates the row instead of adding one.

    A parked request used to get a fresh random id every pass. On a laptop where the
    gate was blocked for 16 h that turned 6 pending events into 38 ``model.*`` rows, all
    with ``attempts: 0`` — queue depth that looked like work and meant nothing, and it
    grew against ``JobStore.prune``'s window until it started pushing out real results.
    The key is the identity the caller already has (event, brief, item) plus the prompt,
    so two genuinely different requests never share a row and retrying the same one does.
    """
    identity = "|".join(
        (
            request.kind,
            request.item_id or request.brief_id,
            hashlib.sha256(request.prompt.encode("utf-8")).hexdigest()[:32],
        )
    )
    return QUEUE_JOB_PREFIX + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

STATUS_OK = "ok"
STATUS_DEFERRED = "deferred"
STATUS_UNAVAILABLE = "unavailable"
STATUS_INVALID = "invalid"
STATUS_REFUSED = "refused"
STATUS_QUEUED = "queued"

#: Why a request did not run, kept separate from ``status`` so the façade can raise
#: the exception the call site already knows how to handle. "The model is not
#: installed" and "another call holds the gate" are both non-runs, and the pipeline
#: reacts to them very differently: one needs an owner action, the other needs patience.
CAUSE_LOW_MEMORY = "low_memory"
CAUSE_MODEL_MISSING = "model_missing"
CAUSE_UNREACHABLE = "unreachable"
CAUSE_PROVIDER_STATE = "provider_state"
CAUSE_GATE_TIMEOUT = "gate_timeout"
CAUSE_CLIENT_ERROR = "client_error"
#: The metered gate refused before dispatch: the price, FX rate, credential or
#: monthly budget did not allow the call. The job carries ``BLOCKED_BUDGET`` in its error.
CAUSE_BUDGET = "budget_blocked"
CAUSE_CREDENTIAL = "credential"
CAUSE_RATE_LIMIT = "rate_limited"

RESULT_STATUS_TO_CALL = {
    STATUS_OK: OK,
    STATUS_DEFERRED: DEFERRED,
    STATUS_UNAVAILABLE: UNAVAILABLE,
    STATUS_INVALID: ERROR,
    STATUS_REFUSED: REFUSED,
    STATUS_QUEUED: DEFERRED,
}

#: Transport exceptions the gateway caught, so the façade can raise the same type a
#: call site was already written to handle. ``InvalidModelOutput`` and
#: :class:`policy.PolicyViolation` are mapped by status above because they carry more
#: than a message.
RE_RAISE = {
    "InsufficientMemory": InsufficientMemory,
    "OllamaModelMissing": OllamaModelMissing,
    "OllamaUnavailable": OllamaUnavailable,
    "OllamaError": OllamaError,
    "CloudAuthError": CloudAuthError,
    "CloudRateLimitError": CloudRateLimitError,
    "CloudUnavailableError": CloudUnavailableError,
    "CloudRequestError": CloudRequestError,
    "CloudError": CloudError,
}


@dataclass(frozen=True)
class ModelRequest:
    """One inference job, labelled enough to be auditable afterwards."""

    prompt: str
    system: str
    num_predict: int
    stage: str = "unlabeled"
    agent: str = "journalist"
    item_id: str = ""
    brief_id: str = ""
    prompt_version: str = ""
    attempts: int = 2

    @property
    def kind(self) -> str:
        return f"{JOB_KIND_PREFIX}{self.stage}"

    def payload(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "system": self.system,
            "num_predict": self.num_predict,
            "stage": self.stage,
            "agent": self.agent,
            "item_id": self.item_id,
            "brief_id": self.brief_id,
            "prompt_version": self.prompt_version,
            "attempts": self.attempts,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "ModelRequest":
        return cls(
            prompt=str(payload.get("prompt") or ""),
            system=str(payload.get("system") or ""),
            num_predict=int(payload.get("num_predict") or 512),
            stage=str(payload.get("stage") or "unlabeled"),
            agent=str(payload.get("agent") or "journalist"),
            item_id=str(payload.get("item_id") or ""),
            brief_id=str(payload.get("brief_id") or ""),
            prompt_version=str(payload.get("prompt_version") or ""),
            attempts=int(payload.get("attempts") or 2),
        )


@dataclass
class GatewayResult:
    """What happened. ``status`` is one of the six module constants."""

    status: str
    payload: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    thinking: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    attempts: int = 0
    repairs: int = 0
    seconds: float = 0.0
    error: str = ""
    job_id: str = ""
    agent_run_id: int = 0
    deferred_until: str = ""
    cause: str = ""
    error_type: str = ""
    #: False when the request never reached the provider — blocked by the gate, or parked
    #: behind a call still holding it. ``provider_calls`` is the record of calls *made*, so
    #: this one flag decides whether the ledger and the provider row may move. Without it a
    #: block was written as "last real attempt at <now>: deferred", and because the next
    #: pass reads that row to decide whether to try, the platform's own caution became the
    #: only reason it stayed cautious: 38 such rows on this install, and no brief for 16 h.
    reached: bool = True
    #: Set when the metered gate allowed the call inside the warning band (≥ ₹640).
    warning: str = ""
    #: Rupees this call was billed at; 0.0 for every local/free call.
    cost_inr: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK

    def as_model_result(self) -> ModelResult:
        return ModelResult(
            payload=self.payload,
            raw=self.raw,
            thinking=self.thinking,
            metrics=self.metrics,
            attempts=self.attempts,
            available_mb=self.metrics.get("available_mb"),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "ok": self.ok,
            "attempts": self.attempts,
            "repairs": self.repairs,
            "seconds": round(self.seconds, 3),
            "error": self.error,
            "job_id": self.job_id,
            "agent_run_id": self.agent_run_id,
            "deferred_until": self.deferred_until,
            "tokens_in": int(self.metrics.get("prompt_tokens") or 0),
            "tokens_out": int(self.metrics.get("generated_tokens") or 0),
            "cost_inr": round(float(self.cost_inr), 6),
            "warning": self.warning,
        }


class GatewayDeferred(OllamaError):
    """Raised at a call site that expects the old exception style.

    It subclasses :class:`lexbrief.ai.client.OllamaError` on purpose: every existing
    handler in ``orchestrator.py``, ``generator.py`` and the social agents catches
    ``OllamaError`` or one of its children, so a deferral stops the stage the same way
    a transport failure always has instead of surfacing as an unexpected crash. The
    pipeline still fails honestly — it never pretences a deferred call produced a brief.
    """

    def __init__(
        self, message: str, *, status: str = STATUS_DEFERRED, cause: str = ""
    ) -> None:
        super().__init__(message)
        self.status = status
        self.cause = cause


class ModelGateway:
    """Queue, gate, call, record. One instance per process is enough."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        connection: sqlite3.Connection | None = None,
        queue_wait_seconds: float = QUEUE_WAIT_SECONDS,
        clock: Callable[[], str] = utc_now,
        timer: Callable[[], float] = time.perf_counter,
        retry_in_minutes: float = 30.0,
        state_probe: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self._timer = timer
        # ``ollama`` is the default, local and zero-cost. Any other declared provider key
        # switches the gateway to the metered cloud path (spec §16): its own host, its own
        # store row (``<vendor>-cloud``), priced from ``model_prices`` before each call.
        self.vendor = str(getattr(settings, "model_provider", "ollama") or "ollama").strip().lower()
        self.metered = self.vendor != "ollama"
        self.provider_id = policy.CLOUD_PROVIDER_IDS.get(self.vendor, self.vendor)
        self._owns_connection = connection is None
        self.conn = connection if connection is not None else _open(settings)
        self.registry = ProviderRegistry(self.conn)
        self.jobs = JobStore(self.conn)
        if client is not None:
            self._client: Any = client
        elif not self.metered:
            self._client = OllamaClient(settings)
        elif self.vendor in policy.CLOUD_MODEL_HOSTS:
            self._client = CloudModelClient(
                settings,
                provider=self.vendor,
                model=getattr(settings, "cloud_model", ""),
                api_key=self._vault_credential,
            )
        else:
            # Unknown vendor: keep the gateway constructible so the gate can refuse with a
            # clear message instead of crashing at import/startup.
            self._client = None
        self._gate = threading.Lock()
        # The queue lock covers inference; this one covers the ledger. They are
        # separate because a second caller parked while the model is busy still has
        # to write its job row, and a gateway connection outlives the thread that
        # opened it, so its statements must not interleave.
        self._db_lock = threading.Lock()
        self.queue_wait_seconds = max(0.0, float(queue_wait_seconds))
        self.retry_in_minutes = max(1.0, float(retry_in_minutes))
        self._state_probe = state_probe
        self.held_for = 0.0

    def close(self) -> None:
        if self._owns_connection:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass

    # -- metered credential --------------------------------------------------

    def _vault_credential(self) -> str:
        """Resolve the cloud API key by vault *name*. The value never leaves the header.

        ``LEXBRIEF_CLOUD_CREDENTIAL`` holds the name of a DPAPI-vault secret, never the
        key itself. Any vault failure becomes :class:`CloudAuthError` with a message
        that carries only the name — never a value, never a fingerprint to guess from.
        """
        name = str(getattr(self.settings, "cloud_credential", "") or "").strip()
        if not name:
            raise CloudAuthError(
                f"no API key for {self.vendor}: store it in the DPAPI vault and set "
                "LEXBRIEF_CLOUD_CREDENTIAL to its name"
            )
        from lexbrief.studio import secret_backends, secrets as vault

        try:
            return secret_backends.resolve_secret(self.conn, self.settings, name)
        except (vault.SecretVaultError, secret_backends.SecretBackendError) as exc:
            raise CloudAuthError(f"cloud credential {name!r} is unavailable: {exc}") from exc
        except ValueError as exc:
            raise CloudAuthError(f"cloud credential name is invalid: {exc}") from exc
        except sqlite3.Error as exc:
            raise CloudAuthError(f"cloud credential {name!r} could not be read: {exc}") from exc

    # -- the client façade --------------------------------------------------

    def client(self, *, agent: str = "journalist", stage: str = "unlabeled") -> "GatewayClient":
        return GatewayClient(self, agent=agent, default_stage=stage)

    # -- status -------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Everything the dashboard needs about inference, from real observations."""
        with self._db_lock:
            state = self.registry.state_of(self.provider_id)
            row = self.registry.row(self.provider_id) or {}
            queue = self.jobs.counts()
            due = len(self.jobs.due(kind=None, limit=200))
            try:
                cost_inr = float(budget.month_spend(self.conn)["inr"])
            except sqlite3.Error:
                cost_inr = 0.0
        model = self.settings.cloud_model if self.metered else self.settings.model
        return {
            "provider": self.provider_id,
            "vendor": self.vendor,
            "metered": self.metered,
            "state": state,
            "observed_detail": str(row.get("detail") or ""),
            "checked_at": str(row.get("checked_at") or ""),
            "model": model,
            "queue": queue,
            "queued_here": due,
            "busy": self._gate.locked(),
            "cost_inr": cost_inr,
            "budget_inr": policy.BUDGET_INR,
        }

    def recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._db_lock:
            return [
                dict(row)
                for row in self.conn.execute(
                    """
                    SELECT agent_run_id, item_id, stage, agent, model, prompt_version,
                           status, attempts, repairs, tokens_in, tokens_out, seconds,
                           error, created_at
                      FROM agent_runs ORDER BY agent_run_id DESC LIMIT ?
                    """,
                    (max(1, int(limit)),),
                ).fetchall()
            ]

    # -- the one call path ---------------------------------------------------

    def generate(
        self,
        request: ModelRequest,
        *,
        job_id: str = "",
        skip_provider_gate: bool = False,
    ) -> GatewayResult:
        """Run one request through the gate. Never raises for an expected failure."""
        started = self._timer()
        result = GatewayResult(status=STATUS_OK, job_id=job_id)

        if not self.metered and not skip_provider_gate:
            blocked = self._provider_gate(request, result, started)
            if blocked is not None:
                return blocked

        acquired = self._gate.acquire(timeout=self.queue_wait_seconds)
        if not acquired:
            result.status = STATUS_QUEUED
            result.cause = CAUSE_GATE_TIMEOUT
            result.reached = False
            result.error = (
                f"another model call still holds the gate after "
                f"{round(self.queue_wait_seconds)}s; the request stays queued"
            )
            self._park(request, result, reason=result.error)
            result.seconds = self._timer() - started
            self._record(request, result)
            return result

        try:
            if self.metered:
                # Inside the one-call gate so two callers cannot both pass the budget
                # check against the same ledger balance before either records its cost.
                # There is no caller-side flag that can skip this hard stop.
                blocked = self._provider_gate(request, result, started)
                if blocked is not None:
                    return blocked
            self.held_for = 0.0
            model_result = self._client.generate_json(
                request.prompt,
                system=request.system,
                num_predict=request.num_predict,
                attempts=request.attempts,
            )
            result.status = STATUS_OK
            result.payload = dict(model_result.payload or {})
            result.raw = model_result.raw
            result.thinking = model_result.thinking
            result.metrics = dict(model_result.metrics or {})
            result.attempts = int(model_result.attempts or 1)
            result.repairs = max(0, result.attempts - 1)
            self._log_release(result)
        except InsufficientMemory as exc:
            result.status = STATUS_DEFERRED
            result.cause = CAUSE_LOW_MEMORY
            result.error_type = type(exc).__name__
            result.error = str(exc)
            self._park(request, result, reason=str(exc))
        except OllamaModelMissing as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_MODEL_MISSING
            result.error_type = type(exc).__name__
            result.error = str(exc)
        except OllamaUnavailable as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_UNREACHABLE
            result.error_type = type(exc).__name__
            result.error = str(exc)
            self._park(request, result, reason=str(exc))
        except InvalidModelOutput as exc:
            result.status = STATUS_INVALID
            result.cause = CAUSE_CLIENT_ERROR
            result.error_type = type(exc).__name__
            result.error = str(exc)
            # The transport gives up after its own retry loop, so the number of tries
            # it was asked to make is the number it made. The cloud client carries the
            # usage it was billed for on the exception so the ledger can still price it.
            carried = dict(getattr(exc, "metrics", {}) or {})
            if carried:
                result.metrics = carried
            result.attempts = int(carried.get("attempts") or max(1, int(request.attempts)))
            result.repairs = max(0, result.attempts - 1)
            result.raw = getattr(exc, "raw", "") or ""
            result.thinking = getattr(exc, "thinking", "") or ""
        except policy.PolicyViolation as exc:
            # The policy refusing a route is a different fact from the model
            # replying badly, and it must not be retried.
            result.status = STATUS_REFUSED
            result.cause = CAUSE_PROVIDER_STATE
            result.error_type = type(exc).__name__
            result.error = str(exc)
        except CloudAuthError as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_CREDENTIAL
            result.error_type = type(exc).__name__
            result.error = str(exc)
        except CloudRateLimitError as exc:
            result.status = STATUS_DEFERRED
            result.cause = CAUSE_RATE_LIMIT
            result.error_type = type(exc).__name__
            result.error = str(exc)
            self._park(request, result, reason=str(exc))
        except CloudUnavailableError as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_UNREACHABLE
            result.error_type = type(exc).__name__
            result.error = str(exc)
            self._park(request, result, reason=str(exc))
        except CloudRequestError as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_CLIENT_ERROR
            result.error_type = type(exc).__name__
            result.error = str(exc)
        except CloudError as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_CLIENT_ERROR
            result.error_type = type(exc).__name__
            result.error = str(exc)
        except OllamaError as exc:
            result.status = STATUS_UNAVAILABLE
            result.cause = CAUSE_CLIENT_ERROR
            result.error_type = type(exc).__name__
            result.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.held_for = self._timer() - started
            self._gate.release()

        result.seconds = self._timer() - started
        self._record(request, result)
        return result

    def _provider_gate(
        self, request: ModelRequest, result: GatewayResult, started: float
    ) -> GatewayResult | None:
        if self.metered:
            return self._metered_gate(request, result, started)
        self._refresh_stale_state()
        block: str | None = None
        message = ""
        cause = CAUSE_PROVIDER_STATE
        with self._db_lock:
            try:
                self.registry.require(MODEL_PROVIDER, allow_queued=True)
            except ProviderManual as exc:
                block, message = STATUS_REFUSED, str(exc)
            except ProviderUnsupported as exc:
                block, message = STATUS_REFUSED, str(exc)
            except ProviderDeferred as exc:
                block, message = STATUS_DEFERRED, str(exc)
            except LookupError as exc:
                block, message, cause = STATUS_UNAVAILABLE, str(exc), CAUSE_CLIENT_ERROR
        if block is None:
            return None
        result.status = block
        result.cause = cause
        result.reached = False
        result.error = message
        if block == STATUS_DEFERRED:
            self._park(request, result, reason=message)
        result.seconds = self._timer() - started
        self._record(request, result)
        return result

    def _metered_gate(
        self, request: ModelRequest, result: GatewayResult, started: float
    ) -> GatewayResult | None:
        """Price, credential and budget checks before one paid request is dispatched.

        Runs before the socket is touched. A refusal here writes the ``agent_runs`` row
        (status ``refused``, error beginning ``BLOCKED_BUDGET`` for a budget stop) and
        never writes ``provider_calls`` or ``budget_ledger``. Returns ``None`` when the
        call may proceed, with ``result.warning`` set if it is inside the ₹640 band.
        """

        def refuse(
            message: str,
            *,
            cause: str = CAUSE_BUDGET,
            status: str = STATUS_REFUSED,
            error_type: str = "",
        ) -> GatewayResult:
            result.status = status
            result.cause = cause
            result.reached = False
            result.error = message
            result.error_type = error_type
            result.seconds = self._timer() - started
            self._record(request, result)
            return result

        if self.vendor not in policy.CLOUD_MODEL_HOSTS:
            return refuse(
                f"unknown model provider {self.vendor!r}; declare one of "
                f"{sorted(policy.CLOUD_MODEL_HOSTS)} or use 'ollama'",
                cause=CAUSE_PROVIDER_STATE,
            )
        model = str(getattr(self.settings, "cloud_model", "") or "").strip()
        if not model:
            return refuse(
                "no cloud model is configured: set LEXBRIEF_CLOUD_MODEL",
                cause=CAUSE_PROVIDER_STATE,
            )

        price = None
        price_error: Exception | None = None
        with self._db_lock:
            try:
                price = budget.price_for(self.conn, self.vendor, model)
            except (budget.BudgetError, sqlite3.Error) as exc:
                price_error = exc
        if price_error is not None:
            return refuse(
                str(price_error),
                cause=CAUSE_PROVIDER_STATE,
                error_type=type(price_error).__name__,
            )

        fx = float(getattr(self.settings, "fx_inr_per_usd", 0.0) or 0.0)
        if fx <= 0:
            return refuse(
                "no exchange rate: set LEXBRIEF_FX_INR_PER_USD to a positive INR per USD rate",
                cause=CAUSE_PROVIDER_STATE,
            )

        credential = getattr(self._client, "credential", None)
        if callable(credential):
            try:
                credential()
            except CloudError as exc:
                return refuse(
                    str(exc),
                    cause=CAUSE_CREDENTIAL,
                    status=STATUS_UNAVAILABLE,
                    error_type=type(exc).__name__,
                )
            except Exception as exc:  # noqa: BLE001 - any vault failure blocks before HTTP
                return refuse(
                    f"cloud credential is unavailable: {exc}",
                    cause=CAUSE_CREDENTIAL,
                    status=STATUS_UNAVAILABLE,
                    error_type=type(exc).__name__,
                )

        # A conservative pre-call estimate: ~4 characters per token plus a small margin,
        # and the caller's output cap. The actual cost is recorded from the provider's
        # reported usage after the call; this only decides admission.
        est_in = max(1, (len(request.system or "") + len(request.prompt or "")) // 4 + 64)
        est_out = max(1, int(request.num_predict or 0))
        try:
            est_usd = budget.cost_usd(price or {}, input_tokens=est_in, output_tokens=est_out)
        except budget.BudgetError as exc:
            return refuse(str(exc), cause=CAUSE_BUDGET, error_type=type(exc).__name__)
        est_inr = est_usd * fx

        decision = None
        decision_error: Exception | None = None
        with self._db_lock:
            try:
                decision = budget.decide(self.conn, estimated_inr=est_inr, actor="automation")
            except (budget.BudgetError, sqlite3.Error) as exc:
                decision_error = exc
        if decision_error is not None:
            return refuse(
                f"BLOCKED_BUDGET: {decision_error}",
                cause=CAUSE_BUDGET,
                error_type=type(decision_error).__name__,
            )
        assert decision is not None
        if not decision.allowed:
            return refuse(
                f"BLOCKED_BUDGET: {decision.reason} (estimated INR {est_inr:.4f} for "
                f"{est_in} in / {est_out} out tokens; spent INR {decision.spent_inr:.2f}; "
                f"ceiling INR {decision.ceiling_inr:.0f}; owner reserve INR "
                f"{policy.OWNER_RESERVE_INR:.0f} is not spendable by automation)",
                cause=CAUSE_BUDGET,
            )
        if decision.state == budget.WARN:
            result.warning = decision.reason
        return None

    def _refresh_stale_state(self) -> None:
        """Re-derive a queued model provider from the machine, once per interval.

        The gate reads a stored state, and nothing in the scheduled path re-probes
        ``ollama``: ``providers.cmd`` is run by hand. So one honest deferral — a real
        low-memory measurement taken on 2026-12-11 at 19:16:49Z — was still deciding
        every pass sixteen hours later, on a machine that had long since had 2,400 MB
        free and a model server answering. The state has to be allowed to expire into a
        measurement, or the platform's caution outlives the reason for it.

        Local only: the probe is the same one ``scripts\\providers.cmd`` runs for this row
        (a loopback request, a RAM read) with ``allow_network=False``, so no metered host
        is contacted on the hot path. A probe that cannot answer changes nothing.

        When it does change something, the change is written to ``ai.log`` by
        :meth:`_log_refresh`. Without that line the only trace of a reopen is the next
        ``provider_calls`` row, and ``providers.row``'s ``detail`` is overwritten by every
        call after it — so proving the latch lifted meant inferring it from the ledger.
        """
        from datetime import datetime, timedelta, timezone

        from lexbrief.providers.catalogue import QUEUED_STATES, UNCHECKED

        if self.metered:
            # The metered route is decided per call by the price/credential/budget gate;
            # this refresh only re-derives the local MODEL_PROVIDER row and never probes.
            return
        moved: tuple[str, str] | None = None
        with self._db_lock:
            row = self.registry.row(MODEL_PROVIDER) or {}
            state = str(row.get("state") or UNCHECKED)
            if state not in QUEUED_STATES and state != UNCHECKED:
                return
            moment = str(row.get("updated_at") or row.get("checked_at") or "")
            try:
                seen = datetime.fromisoformat(moment)
                if seen.tzinfo is None:
                    seen = seen.replace(tzinfo=timezone.utc)
            except ValueError:
                seen = None
            if seen is not None:
                cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.retry_in_minutes)
                if seen > cutoff:
                    return
            probe = self._state_probe or self._default_state_probe
            try:
                result = probe()
            except Exception:  # noqa: BLE001 - a probe that cannot answer is not a verdict
                return
            if result is None:
                return
            try:
                self.registry.apply_check(result)
            except (sqlite3.Error, policy.PolicyViolation, LookupError, ValueError):
                return
            if str(result.state) != state:
                moved = (state, str(result.state))
        self._log_refresh(moved)

    def _log_refresh(self, moved: tuple[str, str] | None) -> None:
        """One ``ai.log`` line for a latch the gate itself lifted, and none for a no-op.

        Outside ``_db_lock`` and wrapped, because this is a diagnostic: a log write that
        cannot happen must never decide whether a model call goes ahead. ``append_log``
        opens in append mode and closes, so the worst an unhappy filesystem can do here is
        lose the line — which is what it was doing before this method existed.
        """
        if moved is None:
            return
        previous, new = moved
        try:
            append_log(
                self.settings,
                "ai",
                f"provider {MODEL_PROVIDER} {previous} -> {new} (gate refresh)",
            )
        except OSError:  # a lost line beats a lost brief
            pass

    def _log_release(self, result: GatewayResult) -> None:
        """One ``ai.log`` line for each model the gate released to buy a call (#123).

        A refusal is already legible: its reason names both readings and lands in
        ``agent_runs.error``. A *recovery* is not — the call simply takes 40 seconds
        longer than the benchmark suggests, because the weights had to come back. This
        is the line that says the pass paid a reload rather than losing an event, and
        like :meth:`_log_refresh` it is wrapped, because a diagnostic may not decide
        whether a model call goes ahead.
        """
        record = (result.metrics or {}).get("model_released_for_ram")
        if not record:
            return
        try:
            append_log(
                self.settings,
                "ai",
                "model released for RAM: "
                f"{record.get('before_mb')} -> {record.get('after_mb')} MB free, "
                f"load floor {record.get('floor')} MB, "
                f"waited {record.get('waited_seconds')} s",
            )
        except OSError:  # a lost line beats a lost brief
            pass

    def _default_state_probe(self) -> Any:
        """The real observation for the model row: loopback status plus free RAM."""
        from lexbrief.providers import checks

        return checks.check_provider(
            spec_for(MODEL_PROVIDER),
            checks.ProbeEnvironment.for_settings(self.settings),
            allow_network=False,
        )

    def _park(self, request: ModelRequest, result: GatewayResult, *, reason: str) -> None:
        """Keep the work for later instead of losing it."""
        if self.jobs is None:
            return
        with self._db_lock:
            identifier = result.job_id or self._enqueue(request).get("job_id", "")
            result.job_id = identifier
            try:
                self.jobs.defer(
                    identifier,
                    reason=reason,
                    retry_in_minutes=self.retry_in_minutes,
                )
                job = self.jobs.get(identifier) or {}
                result.deferred_until = str(job.get("run_after") or "")
            except sqlite3.Error:
                # The ledger is never worth losing the answer over.
                pass

    # -- persistent queue ----------------------------------------------------

    def enqueue(
        self, request: ModelRequest, *, priority: int = 100, run_after: str = ""
    ) -> dict[str, Any]:
        """Write the request before running it, so a crash cannot swallow it."""
        with self._db_lock:
            return self._enqueue(request, priority=priority, run_after=run_after)

    def _enqueue(
        self, request: ModelRequest, *, priority: int = 100, run_after: str = ""
    ) -> dict[str, Any]:
        """The unlocked half of :meth:`enqueue`, for callers already holding it."""
        spec_for(self.provider_id)  # the provider must be declared, or this is a bug
        return self.jobs.create(
            request.kind,
            f"{request.agent} · {request.stage}",
            job_id=queue_job_id(request),
            payload=request.payload(),
            priority=priority,
            run_after=run_after,
        )

    def drain(self, *, limit: int = 1, stage: str | None = None) -> list[GatewayResult]:
        """Run due queued requests, one at a time, oldest first."""
        kind = f"{JOB_KIND_PREFIX}{stage}" if stage else None
        with self._db_lock:
            pending = self.jobs.due(kind=kind, limit=max(1, int(limit)))
            for job in pending:
                self.jobs.start(str(job["job_id"]), worker="gateway")
        results: list[GatewayResult] = []
        for job in pending:
            request = ModelRequest.from_payload(job.get("payload") or {})
            identifier = str(job["job_id"])
            outcome = self.generate(request, job_id=identifier)
            results.append(outcome)
            with self._db_lock:
                if outcome.status == STATUS_OK:
                    self.jobs.finish(
                        identifier,
                        "ok",
                        result=outcome.as_dict(),
                        message=f"{request.stage}: {outcome.attempts} attempt(s), "
                        f"{outcome.metrics.get('generated_tokens', 0)} tokens",
                    )
                elif outcome.status in (STATUS_DEFERRED, STATUS_QUEUED):
                    self.jobs.defer(
                        identifier,
                        reason=outcome.error,
                        retry_in_minutes=self.retry_in_minutes,
                    )
                else:
                    self.jobs.finish(
                        identifier,
                        "error",
                        error=outcome.error,
                        result=outcome.as_dict(),
                    )
        return results

    def queue_depth(self, *, stage: str | None = None) -> int:
        kind = f"{JOB_KIND_PREFIX}{stage}" if stage else None
        with self._db_lock:
            rows = self.conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued','deferred','abandoned')"
                + (" AND kind = ?" if kind else ""),
                (kind,) if kind else (),
            ).fetchall()
        return sum(int(row["n"]) for row in rows)

    # -- the ledger ----------------------------------------------------------

    def _record(self, request: ModelRequest, result: GatewayResult) -> int:
        """One ``agent_runs`` row, one ``provider_calls`` row, and (metered) one ledger row."""
        metrics = result.metrics or {}
        model = (
            str(getattr(self.settings, "cloud_model", "") or "")
            if self.metered
            else self.settings.model
        )
        cost_inr = 0.0
        with self._db_lock:
            if self.metered and result.reached and (
                "prompt_tokens" in metrics or "generated_tokens" in metrics
            ):
                try:
                    endpoint = ""
                    endpoint_fn = getattr(self._client, "endpoint", None)
                    if callable(endpoint_fn):
                        endpoint = str(endpoint_fn())
                    entry = budget.record_usage(
                        self.conn,
                        provider=self.vendor,
                        model=model,
                        input_tokens=int(metrics.get("prompt_tokens") or 0),
                        output_tokens=int(metrics.get("generated_tokens") or 0),
                        cached_tokens=int(metrics.get("cached_tokens") or 0),
                        fx_inr_per_usd=float(
                            getattr(self.settings, "fx_inr_per_usd", 0.0) or 0.0
                        ),
                        workflow=request.stage,
                        endpoint=endpoint,
                        parent_id=request.item_id or request.brief_id,
                        detail={
                            "request_id": str(metrics.get("request_id") or ""),
                            "attempts": int(
                                metrics.get("attempts") or result.attempts or 0
                            ),
                            "stop_reason": str(metrics.get("stop_reason") or ""),
                        },
                    )
                    cost_inr = float(entry["inr"])
                except (budget.BudgetError, sqlite3.Error) as exc:
                    # Never silently record a paid call as ₹0: the run row says so.
                    note = f"ledger: {exc}"
                    result.error = ((result.error + " | ") if result.error else "") + note
            result.cost_inr = cost_inr
            try:
                cursor = self.conn.execute(
                    """
                    INSERT INTO agent_runs (
                        item_id, stage, agent, model, prompt_version, status,
                        attempts, repairs, tokens_in, tokens_out, seconds, cost_inr,
                        error, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        request.item_id or request.brief_id,
                        request.stage,
                        request.agent,
                        model,
                        request.prompt_version,
                        result.status,
                        max(1, int(result.attempts)),
                        max(0, int(result.repairs)),
                        int(metrics.get("prompt_tokens") or 0),
                        int(metrics.get("generated_tokens") or 0),
                        round(max(0.0, float(result.seconds)), 3),
                        round(cost_inr, 8),
                        result.error[:2000],
                        self.clock(),
                    ),
                )
                result.agent_run_id = int(cursor.lastrowid or 0)
            except sqlite3.Error:
                result.agent_run_id = 0

            if result.reached:
                # ``provider_calls`` answers "what did this provider last do for us", and a
                # request stopped in front of the socket has no answer to that. Recording the
                # block anyway is what turned one honest deferral into a permanent one: the
                # row read "last real attempt at <now>: deferred", the next pass believed it,
                # blocked again, and appended to it. 38 of those on this install; the last
                # brief was 16 h 42 m old, on a machine with 2,400 MB free.
                try:
                    self.registry.record_call(
                        CallOutcome(
                            self.provider_id,
                            RESULT_STATUS_TO_CALL.get(result.status, ERROR),
                            seconds=result.seconds,
                            detail=f"{request.stage} · {result.error or result.status}"[:800],
                            item_id=request.item_id or request.brief_id,
                            capability="cloud_model" if self.metered else "model",
                            cost_inr=cost_inr,
                        )
                    )
                except (policy.PolicyViolation, sqlite3.Error, LookupError):
                    pass
        return result.agent_run_id


class GatewayClient:
    """The shape call sites already use, with the gateway behind it.

    ``generator.py``, ``social/instagram.py``, ``social/youtube.py`` and
    ``evaluation.py`` already call ``generate_json`` / ``ensure_ready`` /
    ``check_memory`` on an :class:`OllamaClient`. Swapping in this object keeps every
    one of those calls working — including the exception types, so the orchestrator's
    existing handlers still fire — and adds labelling plus the ledger. Unknown
    attributes fall through to the wrapped client, so anything else it reads is
    unchanged.
    """

    def __init__(
        self, gateway: ModelGateway, *, agent: str = "journalist", default_stage: str = "unlabeled"
    ) -> None:
        self.gateway = gateway
        self.agent = agent
        self.default_stage = default_stage
        self.last_result: GatewayResult | None = None

    def __getattr__(self, name: str) -> Any:
        # settings, _http, status(), and anything the older code paths touch.
        return getattr(self.gateway._client, name)

    def generate_json(
        self,
        prompt: str,
        *,
        system: str,
        num_predict: int,
        attempts: int = 2,
        stage: str = "",
        agent: str = "",
        item_id: str = "",
        brief_id: str = "",
        prompt_version: str = "",
        **_ignored: Any,
    ) -> ModelResult:
        request = ModelRequest(
            prompt=prompt,
            system=system,
            num_predict=num_predict,
            stage=stage or self.default_stage,
            agent=agent or self.agent,
            item_id=item_id,
            brief_id=brief_id,
            prompt_version=prompt_version,
            attempts=attempts,
        )
        result = self.gateway.generate(request)
        self.last_result = result
        if result.status == STATUS_OK:
            return result.as_model_result()
        if result.status == STATUS_INVALID:
            raise InvalidModelOutput(result.error, raw=result.raw, thinking=result.thinking)
        if result.status == STATUS_REFUSED:
            raise policy.PolicyViolation(result.error)
        original = RE_RAISE.get(result.error_type)
        if original is not None:
            # A call site that caught ``OllamaUnavailable`` should still see it, so the
            # façade restores the transport's own type instead of flattening every
            # non-run into one generic error.
            raise original(result.error)
        raise GatewayDeferred(result.error, status=result.status, cause=result.cause)

    def status(self) -> dict[str, Any]:
        return self.gateway.status()

    def provider_state(self) -> str:
        return self.gateway.registry.state_of(self.gateway.provider_id)


def _open(settings: Settings) -> sqlite3.Connection:
    from lexbrief.storage.repo import connect

    # A gateway is process-wide, so its connection has to survive the thread that
    # opened it; every statement it makes is serialised by ``_db_lock``.
    return connect(settings.database_file, shared=True)


_GATEWAYS: dict[str, ModelGateway] = {}
_GATEWAYS_GUARD = threading.Lock()


def gateway_for(settings: Settings, *, sync_registry: bool = True) -> ModelGateway:
    """The one gateway this process uses, so the one-call rule is a fact.

    Keyed by database file, because that is the unit the queue and the ledger live
    in. On first use the provider table is seeded from the declared catalogue — an
    idempotent, additive write that never clobbers an observation — so inference can
    be gated on a real state even on a freshly created database.
    """
    key = str(Path(settings.database_file).resolve())
    with _GATEWAYS_GUARD:
        gateway = _GATEWAYS.get(key)
        if gateway is None:
            gateway = ModelGateway(settings)
            if sync_registry:
                try:
                    gateway.registry.sync()
                except sqlite3.Error:
                    pass
            _GATEWAYS[key] = gateway
        return gateway


def reset_gateway_cache() -> None:
    """Drop the cached instances. Used by tests that point at a temporary database."""
    with _GATEWAYS_GUARD:
        for gateway in _GATEWAYS.values():
            gateway.close()
        _GATEWAYS.clear()


def model_client(
    settings: Settings, *, agent: str = "journalist", stage: str = "unlabeled"
) -> GatewayClient:
    """Drop-in replacement for ``OllamaClient(settings)`` at a pipeline call site."""
    return gateway_for(settings).client(agent=agent, stage=stage)


def queue_report(gateway: ModelGateway) -> str:
    """One line for a console: what is waiting, and what ran most recently."""
    status = gateway.status()
    counts = status["queue"] or {}
    joined = " ".join(f"{name}={counts[name]}" for name in sorted(counts)) or "empty"
    recent = gateway.recent_runs(1)
    tail = ""
    if recent:
        last = recent[0]
        tail = (
            f" · last: {last['stage']} {last['status']} in {float(last['seconds']):.1f}s"
            f" ({int(last['tokens_out'])} tokens)"
        )
    return (
        f"provider {status['state']} · queue {joined} · depth "
        f"{gateway.queue_depth()} · busy={status['busy']}{tail}"
    )


def as_json(gateway: ModelGateway) -> str:
    return json.dumps(
        {
            "status": gateway.status(),
            "recent": gateway.recent_runs(10),
            "budget_inr": policy.BUDGET_INR,
        },
        indent=2,
        ensure_ascii=False,
        default=str,
    )
