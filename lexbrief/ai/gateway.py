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
   a ``provider_calls`` row, with tokens and wall seconds measured from the call, and cost
   pinned at ₹0 by both the code and the schema. A request the gate refused to send writes
   the run only: ``provider_calls`` is the record of what the provider last did, and
   inventing an entry there is how one deferral became permanent.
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

from lexbrief import policy
from lexbrief.ai.client import (
    InvalidModelOutput,
    ModelResult,
    OllamaClient,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
    InsufficientMemory,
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
        self._owns_connection = connection is None
        self.conn = connection if connection is not None else _open(settings)
        self.registry = ProviderRegistry(self.conn)
        self.jobs = JobStore(self.conn)
        self._client = client or OllamaClient(settings)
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

    # -- the client façade --------------------------------------------------

    def client(self, *, agent: str = "journalist", stage: str = "unlabeled") -> "GatewayClient":
        return GatewayClient(self, agent=agent, default_stage=stage)

    # -- status -------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Everything the dashboard needs about inference, from real observations."""
        with self._db_lock:
            state = self.registry.state_of(MODEL_PROVIDER)
            row = self.registry.row(MODEL_PROVIDER) or {}
            queue = self.jobs.counts()
            due = len(self.jobs.due(kind=None, limit=200))
        return {
            "provider": MODEL_PROVIDER,
            "state": state,
            "observed_detail": str(row.get("detail") or ""),
            "checked_at": str(row.get("checked_at") or ""),
            "model": self.settings.model,
            "queue": queue,
            "queued_here": due,
            "busy": self._gate.locked(),
            "cost_inr": 0.0,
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

        if not skip_provider_gate:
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
            # it was asked to make is the number it made.
            result.attempts = max(1, int(request.attempts))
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
        spec_for(MODEL_PROVIDER)  # the provider must be declared, or this is a bug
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
        """One ``agent_runs`` row and one ``provider_calls`` row per attempt."""
        metrics = result.metrics or {}
        with self._db_lock:
            try:
                cursor = self.conn.execute(
                    """
                    INSERT INTO agent_runs (
                        item_id, stage, agent, model, prompt_version, status,
                        attempts, repairs, tokens_in, tokens_out, seconds, cost_inr,
                        error, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        request.item_id or request.brief_id,
                        request.stage,
                        request.agent,
                        self.settings.model,
                        request.prompt_version,
                        result.status,
                        max(1, int(result.attempts)),
                        max(0, int(result.repairs)),
                        int(metrics.get("prompt_tokens") or 0),
                        int(metrics.get("generated_tokens") or 0),
                        round(max(0.0, float(result.seconds)), 3),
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
                            MODEL_PROVIDER,
                            RESULT_STATUS_TO_CALL.get(result.status, ERROR),
                            seconds=result.seconds,
                            detail=f"{request.stage} · {result.error or result.status}"[:800],
                            item_id=request.item_id or request.brief_id,
                            capability="model",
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
        return self.gateway.registry.state_of(MODEL_PROVIDER)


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
