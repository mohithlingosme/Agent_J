"""The model gateway: one door, one call at a time, a ledger behind every attempt.

Phase 1 makes two claims about local inference, and each is testable without a model:

* **nothing runs when it cannot run**, and the request survives to be retried — a low
  memory floor, an unproven provider or an unreachable Ollama produces a *status*, not
  a crash and never a substitute route;
* **one call at a time**, measured by a script that would notice interleaving, plus the
  ``agent_runs`` / ``provider_calls`` rows that make the claim auditable afterwards.

The transport is faked, so these tests never need Ollama, never touch the network, and
never depend on how much RAM the machine running pytest happens to have free.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from lexbrief import policy
from lexbrief.ai.client import (
    InsufficientMemory,
    InvalidModelOutput,
    ModelResult,
    OllamaClient,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
)
from lexbrief.ai.gateway import (
    CAUSE_GATE_TIMEOUT,
    CAUSE_LOW_MEMORY,
    CAUSE_MODEL_MISSING,
    STATUS_DEFERRED,
    STATUS_INVALID,
    STATUS_OK,
    STATUS_QUEUED,
    STATUS_REFUSED,
    STATUS_UNAVAILABLE,
    GatewayClient,
    GatewayDeferred,
    ModelGateway,
    ModelRequest,
    gateway_for,
    model_client,
    queue_report,
    reset_gateway_cache,
)
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.providers.catalogue import (
    CATALOGUE,
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
)
from lexbrief.providers.registry import OK, REFUSED
from lexbrief.storage.repo import connect


@pytest.fixture()
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    return Settings.from_env()


@pytest.fixture()
def conn():
    # ``shared=True`` is what the gateway opens in production: its connection
    # outlives the thread that created it, and some tests exercise exactly that.
    connection = connect(":memory:", shared=True)
    yield connection
    connection.close()


@pytest.fixture()
def script():
    return ScriptedClient()


@pytest.fixture()
def gateway(settings, conn, script):
    gate = ModelGateway(
        settings,
        client=script,
        connection=conn,
        queue_wait_seconds=0.2,
        retry_in_minutes=5.0,
    )
    gate.registry.sync()
    set_state(conn, FREE_AND_AVAILABLE, "probed by test")
    yield gate
    gate.close()


@pytest.fixture(autouse=True)
def clear_gateway_cache():
    yield
    reset_gateway_cache()


class ScriptedClient:
    """Stands in for ``OllamaClient`` and would notice being called twice at once."""

    def __init__(self, *outcomes: Any, hold_seconds: float = 0.0) -> None:
        self.outcomes = list(outcomes) or [answer()]
        self.calls: list[dict[str, Any]] = []
        self.hold_seconds = hold_seconds
        self.active = 0
        self.max_active = 0
        self._counting = threading.Lock()

    def generate_json(
        self, prompt, *, system, num_predict, attempts=2, **labels
    ) -> ModelResult:
        with self._counting:
            self.calls.append(
                {"prompt": prompt, "attempts": attempts, "labels": labels}
            )
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        try:
            if self.hold_seconds:
                time.sleep(self.hold_seconds)
        finally:
            with self._counting:
                self.active -= 1
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def ensure_ready(self) -> dict[str, Any]:
        return {"base_url": "http://127.0.0.1:11434", "version": "fake", "model": "fake"}

    def check_memory(self) -> float:
        return 4000.0

    @property
    def call_count(self) -> int:
        return len(self.calls)


def answer(
    payload: dict[str, Any] | None = None,
    *,
    tokens: int = 42,
    attempts: int = 1,
) -> ModelResult:
    return ModelResult(
        payload=payload or {"headline": "test"},
        raw='{"headline": "test"}',
        thinking="",
        metrics={
            "prompt_tokens": 120,
            "generated_tokens": tokens,
            "wall_seconds": 1.5,
            "available_mb": 3100.0,
        },
        attempts=attempts,
    )


def request(stage: str = "brief", **fields: Any) -> ModelRequest:
    return ModelRequest(
        prompt=f"prompt for {stage}",
        system="system",
        num_predict=512,
        stage=stage,
        **fields,
    )


def set_state(conn: sqlite3.Connection, state: str, detail: str = "") -> None:
    conn.execute(
        "UPDATE providers SET state = ?, detail = ?, checked_at = ? WHERE provider_id = 'ollama'",
        (state, detail, "2026-12-11T00:00:00+00:00"),
    )


def rows(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]


def job(conn: sqlite3.Connection, job_id: str) -> dict[str, Any]:
    """A stored job with its payload and result parsed, the way the queue reads it."""
    return JobStore(conn).get(job_id) or {}


# -- the ledger ---------------------------------------------------------------


def test_a_successful_call_records_one_run_and_one_call_at_zero_rupees(gateway, conn):
    result = gateway.generate(request())

    assert result.status == STATUS_OK and result.ok
    runs = rows(conn, "agent_runs")
    calls = rows(conn, "provider_calls")
    assert len(runs) == 1 and len(calls) == 1
    assert runs[0]["cost_inr"] == 0 and calls[0]["cost_inr"] == 0
    assert runs[0]["status"] == "ok"
    assert runs[0]["tokens_in"] == 120 and runs[0]["tokens_out"] == 42
    assert runs[0]["seconds"] >= 0
    assert calls[0]["status"] == OK and calls[0]["capability"] == "model"


def test_every_run_is_labelled_enough_to_be_audited(gateway, conn):
    gateway.generate(
        request(
            "brief",
            agent="editor",
            item_id="evt_1",
            prompt_version="brief-v3",
        )
    )
    run = rows(conn, "agent_runs")[0]
    assert run["stage"] == "brief"
    assert run["agent"] == "editor"
    assert run["item_id"] == "evt_1"
    assert run["prompt_version"] == "brief-v3"
    assert run["model"] == gateway.settings.model


def test_the_schema_takes_a_metered_run_but_refuses_a_negative_one(gateway, conn):
    conn.execute(
        "INSERT INTO agent_runs (stage, agent, status, cost_inr, created_at)"
        " VALUES ('brief', 'journalist', 'ok', 4.50, '2026-12-11T00:00:00+00:00')"
    )
    assert conn.execute(
        "SELECT cost_inr FROM agent_runs ORDER BY agent_run_id DESC LIMIT 1"
    ).fetchone()[0] == 4.5
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO agent_runs (stage, agent, status, cost_inr, created_at)"
            " VALUES ('brief', 'journalist', 'ok', -4.50, '2026-12-11T00:00:00+00:00')"
        )


def test_a_repair_the_transport_counted_lands_in_the_ledger(gateway, conn):
    """The retry loop lives in the transport; the gateway's job is to record it."""
    gateway._client.outcomes = [answer(attempts=2)]

    result = gateway.generate(request())

    assert result.status == STATUS_OK
    assert result.attempts == 2 and result.repairs == 1
    run = rows(conn, "agent_runs")[0]
    assert run["attempts"] == 2 and run["repairs"] == 1
    assert rows(conn, "provider_calls")[0]["status"] == OK


def test_a_reply_that_parsed_first_time_records_no_repair(gateway, conn):
    result = gateway.generate(request())
    assert result.repairs == 0
    run = rows(conn, "agent_runs")[0]
    assert run["attempts"] == 1 and run["repairs"] == 0


def test_a_reply_that_stays_malformed_is_recorded_as_a_failure(gateway, conn):
    gateway._client.outcomes = [
        InvalidModelOutput("model returned an empty response (after 2 attempt(s))")
    ]

    result = gateway.generate(request())

    assert result.status == STATUS_INVALID
    assert "empty response" in result.error
    assert result.attempts == 2 and result.repairs == 1
    run = rows(conn, "agent_runs")[0]
    assert run["status"] == "invalid" and run["repairs"] == 1
    # A bad answer is not a resource problem, so nothing is queued for retry.
    assert rows(conn, "jobs") == []


def test_the_answer_and_its_metrics_survive_into_the_result(gateway):
    result = gateway.generate(request())
    model_result = result.as_model_result()
    assert model_result.payload == {"headline": "test"}
    assert model_result.metrics["generated_tokens"] == 42
    assert result.as_dict()["tokens_out"] == 42


# -- not running is a status, not a crash -------------------------------------


def test_low_memory_parks_the_request_instead_of_failing_it(gateway, conn):
    gateway._client.outcomes = [
        InsufficientMemory("only 900 MB free, below the 1500 MB load floor")
    ]

    result = gateway.generate(request())

    assert result.status == STATUS_DEFERRED
    assert result.cause == CAUSE_LOW_MEMORY
    jobs = rows(conn, "jobs")
    assert len(jobs) == 1
    assert jobs[0]["status"] == "deferred"
    assert jobs[0]["run_after"] > "2026-12-11T00:00:00+00:00"
    assert "900 MB" in jobs[0]["message"]
    assert result.deferred_until == jobs[0]["run_after"]


def test_a_parked_request_keeps_its_prompt_so_nothing_is_lost(gateway, conn):
    gateway._client.outcomes = [InsufficientMemory("only 800 MB free")]
    result = gateway.generate(request("extraction"))

    stored = job(conn, result.job_id)
    assert stored["payload"]["prompt"] == "prompt for extraction"
    assert stored["payload"]["stage"] == "extraction"


def test_a_low_memory_deferral_updates_the_provider_state(gateway):
    gateway._client.outcomes = [InsufficientMemory("only 700 MB free")]
    gateway.generate(request())
    assert gateway.registry.state_of("ollama") == FREE_BUT_QUEUED


def test_an_unreachable_ollama_stays_queued_rather_than_retried_against_the_clock(
    gateway, conn
):
    gateway._client.outcomes = [OllamaUnavailable("Ollama request failed: refused")]
    result = gateway.generate(request())

    assert result.status == STATUS_UNAVAILABLE
    assert rows(conn, "jobs")[0]["status"] == "deferred"
    assert gateway.registry.state_of("ollama") == TEMPORARILY_UNAVAILABLE


def test_a_model_that_is_not_installed_is_not_requeued_for_a_rerun(gateway, conn):
    gateway._client.outcomes = [OllamaModelMissing("deepseek-r1:latest is not installed")]
    result = gateway.generate(request())

    assert result.status == STATUS_UNAVAILABLE
    assert result.cause == CAUSE_MODEL_MISSING
    # Retrying cannot pull a model; that is an owner action, so the queue stays clean.
    assert rows(conn, "jobs") == []


def test_a_policy_refusal_is_never_retried_or_routed_elsewhere(gateway, conn):
    gateway._client.outcomes = [
        policy.PolicyViolation("185.199.108.153 is not an allowed host for model")
    ]
    result = gateway.generate(request())

    assert result.status == STATUS_REFUSED
    assert rows(conn, "jobs") == []
    assert rows(conn, "provider_calls")[0]["status"] == REFUSED
    assert gateway.registry.state_of("ollama") == UNSUPPORTED_OR_PAID
    assert result.as_dict()["status"] == "refused"


# -- the provider gate runs before the socket --------------------------------


def test_an_unproven_provider_is_not_claimed_to_work(gateway, script):
    set_state(gateway.conn, UNCHECKED, "")
    result = gateway.generate(request())

    assert result.status == STATUS_DEFERRED
    assert script.calls == []


def test_a_queued_provider_state_defers_without_touching_the_client(gateway, script):
    set_state(gateway.conn, TEMPORARILY_UNAVAILABLE, "server did not answer")
    result = gateway.generate(request())

    assert result.status == STATUS_DEFERRED
    assert script.calls == []
    assert "TEMPORARILY_UNAVAILABLE" in result.error
    assert "queued" in result.error


def test_a_missing_provider_row_defers_instead_of_guessing_availability(gateway, script):
    gateway.conn.execute("DELETE FROM providers WHERE provider_id = 'ollama'")
    result = gateway.generate(request())

    assert result.status == STATUS_REFUSED
    assert script.calls == []
    assert "providers.cmd" in result.error


def test_a_manual_inference_route_cannot_be_silently_used(gateway, script):
    from lexbrief.providers.catalogue import MANUAL_BROWSER_REQUIRED

    set_state(gateway.conn, MANUAL_BROWSER_REQUIRED, "owner drives this by hand")
    result = gateway.generate(request())

    assert result.status == STATUS_REFUSED
    assert script.calls == []


def test_a_paid_shaped_inference_host_is_refused_before_any_request(settings, conn):
    """The guard sits in front of the socket, so a metered host never sees a byte."""

    class RefusingHTTP:
        def __init__(self) -> None:
            self.posted: list[str] = []

        def post(self, url, **_kwargs):
            self.posted.append(url)
            raise AssertionError("a guarded endpoint must never be posted to")

        def get(self, url, **_kwargs):
            # Not resident, so the client asks for the full load floor and moves on
            # to the call — where policy is supposed to stop it.
            return SimpleNamespace(status_code=404, json=lambda: {})

    remote = replace(settings, ollama_base_url="https://inference.example.com")
    http = RefusingHTTP()
    client = OllamaClient(
        remote, http=http, memory_probe=lambda: {"available_mb": 5000.0}
    )
    gate = ModelGateway(remote, client=client, connection=conn)
    gate.registry.sync()
    set_state(conn, FREE_AND_AVAILABLE, "probed by test")

    result = gate.generate(request())

    assert result.status == STATUS_REFUSED
    assert http.posted == []
    assert "loopback" in result.error
    assert rows(conn, "provider_calls")[0]["status"] == REFUSED
    gate.close()


# -- one call at a time -------------------------------------------------------


def test_two_callers_run_one_after_the_other_never_together(script):
    script.outcomes = [answer()]
    script.hold_seconds = 0.15
    connection = connect(":memory:", shared=True)
    gate = ModelGateway(
        Settings.from_env(),
        client=script,
        connection=connection,
        queue_wait_seconds=10.0,
    )
    gate.registry.sync()
    set_state(gate.conn, FREE_AND_AVAILABLE, "probed by test")

    results: list[GatewayResult] = []
    collecting = threading.Lock()

    def call() -> None:
        outcome = gate.generate(request())
        with collecting:
            results.append(outcome)

    threads = [threading.Thread(target=call) for _ in range(3)]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - started

    assert len(results) == 3
    assert all(result.status == STATUS_OK for result in results)
    assert script.max_active == 1, "two inferences were resident at once"
    assert script.call_count == 3
    assert elapsed >= 3 * 0.15 * 0.6, "the gate did not actually serialise the calls"
    gate.close()
    connection.close()


def test_a_caller_that_waits_too_long_is_queued_not_dropped(gateway, conn):
    script = gateway._client
    script.hold_seconds = 0.6
    holder = threading.Thread(target=lambda: gateway.generate(request("brief")))
    holder.start()
    time.sleep(0.05)

    result = gateway.generate(request("extraction"))
    holder.join()

    assert result.status == STATUS_QUEUED
    assert result.cause == CAUSE_GATE_TIMEOUT
    assert "stays queued" in result.error
    stored = job(conn, result.job_id)
    assert stored["status"] == "deferred"
    assert stored["payload"]["stage"] == "extraction"


def test_the_gate_is_released_after_a_failure_so_the_next_call_can_run(gateway):
    gateway._client.outcomes = [OllamaUnavailable("socket closed"), answer()]
    first = gateway.generate(request())
    assert first.status == STATUS_UNAVAILABLE
    assert gateway._gate.acquire(blocking=False), "the gate stayed held"
    gateway._gate.release()


def test_the_gate_is_released_after_a_deferral(gateway):
    gateway._client.outcomes = [InsufficientMemory("only 500 MB free"), answer()]
    gateway.generate(request())
    assert gateway._gate.acquire(blocking=False)
    gateway._gate.release()


# -- the persistent queue -----------------------------------------------------


def test_enqueue_writes_the_request_before_anything_runs(gateway, conn):
    job_row = gateway.enqueue(request("brief", item_id="evt_9"))
    assert job_row["status"] == "queued"
    assert job_row["kind"] == "model.brief"
    assert job(conn, job_row["job_id"])["payload"]["item_id"] == "evt_9"
    assert gateway._client.calls == []


def test_drain_runs_a_queued_request_and_marks_it_finished(gateway, conn):
    queued = gateway.enqueue(request("brief"))
    results = gateway.drain(limit=3)

    assert [result.status for result in results] == [STATUS_OK]
    stored = job(conn, queued["job_id"])
    assert stored["status"] == "ok"
    assert stored["result"]["tokens_out"] == 42
    assert "42 tokens" in stored["message"]
    assert gateway.queue_depth() == 0


def test_drain_of_a_still_deferred_call_leaves_the_job_for_the_next_pass(gateway, conn):
    script = gateway._client
    script.outcomes = [InsufficientMemory("only 600 MB free")]
    queued = gateway.enqueue(request("extraction"))

    results = gateway.drain(limit=2)
    assert results[0].status == STATUS_DEFERRED
    stored = job(conn, queued["job_id"])
    assert stored["status"] == "deferred"
    assert stored["attempts"] == 1
    assert gateway.queue_depth() == 1

    # The machine recovered, and a fresh observation says so; the row was parked in
    # the future, so an immediate pass finds nothing to do until it is due.
    script.outcomes = [answer()]
    assert gateway.drain(limit=2) == []
    conn.execute("UPDATE jobs SET run_after = ''")
    set_state(gateway.conn, FREE_AND_AVAILABLE, "re-probed by test")
    assert [r.status for r in gateway.drain(limit=2)] == [STATUS_OK]
    assert job(conn, queued["job_id"])["attempts"] == 2


def test_drain_only_takes_its_own_stage_when_asked(gateway):
    gateway.enqueue(request("brief"))
    gateway.enqueue(request("extraction"))
    results = gateway.drain(limit=5, stage="extraction")
    assert [result.status for result in results] == [STATUS_OK]
    assert gateway._client.calls[0]["prompt"] == "prompt for extraction"


def test_a_job_recorded_by_drain_still_writes_one_ledger_row_per_attempt(gateway, conn):
    gateway.enqueue(request("brief"))
    gateway.drain(limit=1)
    assert len(rows(conn, "agent_runs")) == 1
    assert len(rows(conn, "provider_calls")) == 1


def test_queue_depth_counts_only_open_gateway_jobs(gateway, conn):
    gateway.enqueue(request("brief"))
    conn.execute(
        "INSERT INTO jobs (job_id, kind, status, created_at, updated_at)"
        " VALUES ('job_other', 'panel.run', 'deferred', '2026-12-11T00:00:00+00:00',"
        " '2026-12-11T00:00:00+00:00')"
    )
    assert gateway.queue_depth() == 2
    assert gateway.queue_depth(stage="brief") == 1


# -- the façade call sites already use ----------------------------------------


def gateway_client(gateway, *, stage: str = "brief") -> GatewayClient:
    return gateway.client(agent="journalist", stage=stage)


def test_the_faade_returns_the_same_model_result_shape(gateway):
    client = gateway_client(gateway)
    result = client.generate_json("p", system="s", num_predict=512, attempts=2)
    assert isinstance(result, ModelResult)
    assert result.payload == {"headline": "test"}
    assert client.last_result.status == STATUS_OK
    assert client.last_result.attempts == 1


def test_the_faade_labels_the_call_it_makes(gateway, conn):
    gateway_client(gateway, stage="extraction").generate_json(
        "p", system="s", num_predict=512, stage="extraction", item_id="evt_3"
    )
    assert rows(conn, "agent_runs")[0]["stage"] == "extraction"
    assert rows(conn, "agent_runs")[0]["item_id"] == "evt_3"


def test_the_faade_raises_the_exception_types_the_pipeline_already_handles(gateway):
    gateway._client.outcomes = [InvalidModelOutput("not json after 2 attempt(s)")]
    with pytest.raises(InvalidModelOutput):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)


def test_a_deferral_surfaces_as_an_ollama_error_so_handlers_still_fire(gateway):
    gateway._client.outcomes = [InsufficientMemory("only 300 MB free"), answer()]
    client = gateway_client(gateway)
    with pytest.raises(InsufficientMemory):
        client.generate_json("p", system="s", num_predict=8)
    assert gateway._gate.acquire(blocking=False)
    gateway._gate.release()


def test_a_provider_deferral_raises_the_ollama_base_class(gateway):
    set_state(gateway.conn, FREE_BUT_QUEUED, "RAM floor not met")
    client = gateway_client(gateway)
    with pytest.raises(OllamaError) as caught:
        client.generate_json("p", system="s", num_predict=8)
    assert isinstance(caught.value, GatewayDeferred)
    assert caught.value.status == STATUS_DEFERRED


def test_model_missing_and_unreachable_keep_their_own_types(gateway):
    gateway._client.outcomes = [OllamaModelMissing("not installed")]
    with pytest.raises(OllamaModelMissing):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)

    # Each call below is its own observation, so the test re-states the machine.
    set_state(gateway.conn, FREE_AND_AVAILABLE, "re-probed by test")
    gateway._client.outcomes = [OllamaUnavailable("no server")]
    with pytest.raises(OllamaUnavailable):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)


def test_a_state_the_last_real_call_produced_blocks_the_next_one(gateway, script):
    """One genuine failure is enough to stop the next call reaching the socket.

    After a model-missing attempt the registry says so, and the gate acts on that
    instead of letting every caller repeat a request that cannot succeed.
    """
    gateway._client.outcomes = [OllamaModelMissing("not installed")]
    with pytest.raises(OllamaModelMissing):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)
    calls_before = script.call_count
    with pytest.raises(OllamaError):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)
    assert script.call_count == calls_before


def test_a_policy_refusal_raises_policy_violation_not_a_generic_error(gateway):
    gateway._client.outcomes = [policy.PolicyViolation("host not allowed"), answer()]
    with pytest.raises(policy.PolicyViolation):
        gateway_client(gateway).generate_json("p", system="s", num_predict=8)


def test_unknown_attributes_fall_through_to_the_wrapped_client(settings, conn):
    class Inner:
        def __init__(self) -> None:
            self.settings = settings

        def ensure_ready(self) -> dict[str, Any]:
            return {"base_url": settings.ollama_base_url, "model": settings.model}

        def check_memory(self) -> float:
            return 6000.0

    inner = Inner()
    gate = ModelGateway(settings, client=inner, connection=conn)
    gate.registry.sync()
    client = gate.client()
    assert client.settings is settings
    assert client.check_memory() == 6000.0
    assert client.ensure_ready()["model"] == settings.model
    assert client.provider_state() == UNCHECKED
    gate.close()


def test_the_client_status_reports_the_gate_not_a_number_it_does_not_have(
    gateway, conn
):
    status = gateway_client(gateway).status()
    assert status["cost_inr"] == 0.0
    assert status["provider"] == "ollama"
    assert status["state"] == FREE_AND_AVAILABLE
    assert isinstance(status["busy"], bool)
    assert status["model"] == gateway.settings.model


# -- process-wide singleton ---------------------------------------------------


def test_one_database_gets_one_gateway_so_one_lock_rules_it(settings):
    first = gateway_for(settings)
    second = gateway_for(settings)
    assert first is second
    assert model_client(settings) is not model_client(settings)
    assert model_client(settings).gateway is first
    first.close()


def test_the_singleton_seeds_the_provider_table_it_needs_to_gate(settings):
    gate = gateway_for(settings)
    assert gate.registry.state_of("ollama") == UNCHECKED
    assert gate.conn.execute(
        "SELECT COUNT(*) FROM providers"
    ).fetchone()[0] == len(CATALOGUE)


def test_a_different_database_gets_its_own_gateway(settings, tmp_path):
    other = replace(settings, database_file=tmp_path / "second.db")
    assert gateway_for(settings) is not gateway_for(other)
    reset_gateway_cache()


# -- reporting without invention ---------------------------------------------


def test_the_report_shows_measured_counts_and_nothing_else(gateway):
    gateway.generate(request())
    line = queue_report(gateway)
    assert "provider FREE_AND_AVAILABLE" in line
    assert "depth 0" in line
    assert "last: brief ok" in line
    assert "₹" not in line


def test_an_empty_gateway_reports_an_empty_queue(gateway):
    assert "empty" in queue_report(gateway)


def test_as_json_reports_the_owner_envelope_and_the_real_month_spend(settings, conn):
    import json

    from lexbrief import budget

    gate = ModelGateway(settings, client=ScriptedClient(), connection=conn)
    gate.registry.sync()
    from lexbrief.ai.gateway import as_json

    payload = json.loads(as_json(gate))
    assert payload["budget_inr"] == policy.BUDGET_INR == 1000.0
    assert payload["status"]["budget_inr"] == budget.BUDGET_INR
    assert payload["status"]["cost_inr"] == 0.0
    assert payload["recent"] == []
    gate.close()


def test_the_status_line_reads_rows_without_probing_anything(settings, conn):
    """``lexbrief-pipeline status`` must be safe to run while a brief is generating."""

    from lexbrief.pipeline_cli import _model_facts, _model_line
    from lexbrief.storage.repo import Repository

    repo = Repository(conn)
    gate = ModelGateway(settings, client=ScriptedClient(), connection=conn)
    gate.registry.sync()
    set_state(conn, FREE_AND_AVAILABLE, "probed by test")
    gate.generate(request("brief", item_id="evt_1"))

    facts = _model_facts(settings, repo)
    line = _model_line(facts)
    assert facts["state"] == FREE_AND_AVAILABLE
    assert facts["cost_inr"] == 0
    assert facts["last"]["stage"] == "brief"
    assert line.startswith("model FREE_AND_AVAILABLE | queued 0 | depth 0 | cost ₹0")
    assert "last call brief ok" in line
    assert "0 repairs" in line
    gate.close()


def test_an_empty_ledger_produces_an_honest_status_line(settings, conn):
    from lexbrief.pipeline_cli import _model_facts, _model_line
    from lexbrief.storage.repo import Repository

    line = _model_line(_model_facts(settings, Repository(conn)))
    assert "model unchecked" in line
    assert "last call" not in line, "nothing ran, so nothing may be claimed"
    assert "cost ₹0" in line


# -- nothing bypasses the door ------------------------------------------------


def test_no_pipeline_module_constructs_a_transport_directly():
    """The gateway is the only place that builds an ``OllamaClient`` for real use.

    A call site that builds its own client would skip the provider gate and the
    ledger, which is exactly what this phase exists to prevent, so the rule is
    enforced by the suite rather than by review.
    """
    from pathlib import Path

    import lexbrief

    root = Path(lexbrief.__file__).resolve().parent
    allowed = {root / "ai" / "gateway.py", root / "ai" / "client.py"}
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if path in allowed or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith('"""'):
                continue
            if "OllamaClient(" in stripped and "import" not in stripped:
                offenders.append(f"{path.name}: {stripped}")
    assert offenders == []


def test_the_pipeline_modules_all_route_through_the_gateway():
    from pathlib import Path

    import lexbrief

    root = Path(lexbrief.__file__).resolve().parent
    for name in (
        "ai/generator.py",
        "evaluation.py",
        "orchestrator.py",
        "pipeline_cli.py",
        "social/instagram.py",
        "social/youtube.py",
    ):
        text = (root / name).read_text(encoding="utf-8")
        assert "model_client(" in text, f"{name} still builds its own model client"
