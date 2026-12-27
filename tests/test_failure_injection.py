"""Failure injection against the queue, the ledger and the renderer (Phase 8, #102).

Phase 8's acceptance test is not "does the happy path work" — it is "what happens when the
machine gives way, and does the platform say so afterwards". Every case below breaks
something on purpose: a provider that stops answering, a gate another process will never
release, a browser killed between the first byte and the rename, a ledger write that dies
in the middle. Then it checks the two things that matter: **the state left behind is
true**, and **the same call recovers**.

Seven promises, each of them broken by the code before this task or untested:

1. **A call that never reached the provider is not a call.** It leaves no ``provider_calls``
   row and moves no provider state, because the row says "last real attempt" and the state
   is what the next caller gates on. Measured live on this install: one genuine low-RAM
   deferral on 2026-12-11T19:16:49Z latched ``ollama`` into ``FREE_BUT_QUEUED``, every
   scheduled pass then recorded its own block as a fresh "real attempt", and by
   2026-12-12T12:42Z the chained detail was 400 characters of nothing but echoes. No brief
   had been written for 16 h 42 m while Ollama answered ``/api/tags`` with the model
   installed and 2,400 MB free.
2. **A latched state reopens by itself.** A queued state older than the retry interval is
   re-derived from a real probe instead of being trusted forever.
3. **A deferral does not retire a story.** "Could not try" leaves the event ``pending``;
   only "the model answered badly" writes an error brief.
4. **Parked work is one row per request**, re-queued with a backoff, not one row per
   attempt.
5. **A failed run row names why.** ``runs.error`` is never empty for a pass that did not
   finish cleanly.
6. **A renderer that dies mid-write leaves nothing that claims to be a card**, and the
   retry completes the file.
7. **A ledger write that dies halfway is healed by the same call**, not frozen half-done.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import struct
import threading
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from lexbrief.ai.client import InsufficientMemory, ModelResult, OllamaError
from lexbrief.ai.generator import generate_pending
from lexbrief.ai.gateway import (
    CAUSE_GATE_TIMEOUT,
    STATUS_DEFERRED,
    STATUS_OK,
    STATUS_QUEUED,
    STATUS_UNAVAILABLE,
    GatewayDeferred,
    ModelGateway,
    ModelRequest,
    queue_job_id,
    reset_gateway_cache,
)
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.maintenance import (
    events_a_deferral_retired,
    format_report,
    reconcile_burned_events,
    run_maintenance,
    summarize,
)
from lexbrief.processing.text import content_hash
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    TEMPORARILY_UNAVAILABLE,
)
from lexbrief.providers.checks import CheckResult
from lexbrief.storage.repo import Repository, connect
from lexbrief.sysinfo import utc_now

#: "Fresh" has to mean fresh against the real clock. A fixed stamp here would be hours old by
#: the time the suite runs, so every "the state is recent" case would silently test the
#: re-probe path instead. A module-level stamp is also too old by mid-suite: a full run takes
#: longer than the gateway's retry_in_minutes window, so the freshness-dependent fixtures
#: below take ``utc_now()`` at the moment the test runs, not when this file is imported.
NOW = utc_now()
#: Older than any retry interval the gateway uses, so a state stamped this long ago is stale.
LONG_AGO = (datetime.now(timezone.utc) - timedelta(days=11)).isoformat(timespec="seconds")

# A stored article whose text is the corpus the evidence ledger checks claims against.
BODY = (
    "NEW DELHI: A bench of the Delhi High Court on Tuesday in Rural Machinery Ltd v. Kiran "
    "Steels Pvt Ltd (2024) 3 SCR 456 read Section 37 of the Arbitration Act, 1996 and ordered "
    "a refund of 8.7 per cent, saying: \u201cThe creditor cannot be made to wait.\u201d The order is at "
    "https://example.com/orders/rural-machinery."
)
QUOTE_CLAIM = "The creditor cannot be made to wait."
SOURCE_URL = "https://example.com/orders/rural-machinery"
SOURCE_TITLE = "High Court orders refund in Rural Machinery case"
SVG = "<svg xmlns='http://www.w3.org/2000/svg' width='40' height='20'/>"


# --------------------------------------------------------------------------
# fixtures and fakes
# --------------------------------------------------------------------------


@pytest.fixture()
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = connect(":memory:", shared=True)
    yield connection
    connection.close()


@pytest.fixture(autouse=True)
def clear_gateway_cache():
    yield
    reset_gateway_cache()


class ScriptedClient:
    """The transport, with a script the test controls and a log of what it was asked."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes) or [answer()]
        self.calls: list[dict[str, Any]] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        with self._lock:
            self.calls.append({"prompt": prompt, "labels": labels})
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        try:
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        finally:
            with self._lock:
                self.active -= 1

    def ensure_ready(self) -> dict[str, Any]:
        return {"base_url": "http://127.0.0.1:11434", "version": "fake", "model": "fake"}

    def check_memory(self) -> float:
        return 4000.0


class DeferredClient:
    """A transport that refuses to start because the machine is busy.

    This is what the gateway-backed client raises when the gate blocks, and it is the
    exception the generator used to file under "the model answered badly".
    """

    def __init__(self) -> None:
        self.calls = 0

    def ensure_ready(self) -> dict[str, Any]:
        return {"base_url": "http://127.0.0.1:11434", "version": "fake", "model": "fake"}

    def check_memory(self) -> float:
        return 4000.0

    def generate_json(self, *args: Any, **kwargs: Any) -> ModelResult:
        self.calls += 1
        raise GatewayDeferred("ollama is FREE_BUT_QUEUED: the machine is busy")


class RudeClient(DeferredClient):
    """A transport that *was* asked and answered badly — the genuine failure case."""

    def generate_json(self, *args: Any, **kwargs: Any) -> ModelResult:
        self.calls += 1
        raise OllamaError("the model returned no headline")


def answer(payload: dict[str, Any] | None = None, *, tokens: int = 42) -> ModelResult:
    return ModelResult(
        payload=payload or {"headline": "test"},
        raw='{"headline": "test"}',
        thinking="",
        metrics={"prompt_tokens": 120, "generated_tokens": tokens, "available_mb": 3100.0},
        attempts=1,
    )


def request(stage: str = "brief", **fields: Any) -> ModelRequest:
    """One model request. The prompt carries the identity so two events differ throughout."""
    return ModelRequest(
        prompt=f"prompt for {stage} {fields.get('item_id', fields.get('brief_id', ''))}".strip(),
        system="system",
        num_predict=512,
        stage=stage,
        **fields,
    )


def rows(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(r) for r in connection.execute(f"SELECT * FROM {table}").fetchall()]


def provider_row(connection: sqlite3.Connection) -> dict[str, Any]:
    return dict(
        connection.execute("SELECT * FROM providers WHERE provider_id = 'ollama'").fetchone()
    )


def stamp_state(
    connection: sqlite3.Connection,
    state: str,
    detail: str,
    *,
    updated_at: str | None = None,
) -> None:
    """Write a provider row the way an observation would have written it.

    ``updated_at`` defaults to the clock at call time, so "fresh" means fresh when the test
    runs; pass ``LONG_AGO`` (or another old stamp) for the stale cases.
    """
    stamp = utc_now() if updated_at is None else updated_at
    connection.execute(
        """
        UPDATE providers
           SET state = ?, detail = ?, updated_at = ?, checked_at = ?
         WHERE provider_id = 'ollama'
        """,
        (state, detail, stamp, stamp),
    )


def later(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(
        timespec="seconds"
    )


def probe(state: str, detail: str) -> CheckResult:
    """A stand-in for ``checks.check_provider`` — a measured answer, no socket."""
    return CheckResult("ollama", state, detail, evidence="injected probe", quota_reported="")


def build_gateway(
    settings: Settings,
    connection: sqlite3.Connection,
    client: Any,
    *,
    state_probe: Any = None,
    retry_in_minutes: float = 30.0,
    queue_wait_seconds: float = 0.2,
) -> ModelGateway:
    gate = ModelGateway(
        settings,
        client=client,
        connection=connection,
        queue_wait_seconds=queue_wait_seconds,
        retry_in_minutes=retry_in_minutes,
        state_probe=state_probe,
    )
    gate.registry.sync()
    return gate


# --------------------------------------------------------------------------
# 1. a call that never reached the provider is not a call
# --------------------------------------------------------------------------


def test_a_gate_block_leaves_the_provider_row_as_the_last_real_observation(
    settings, conn
):
    """The deadlock, in one test.

    The old code wrote ``last real attempt at <now>: deferred — …`` for a request that was
    stopped in front of the socket, so the row that the next pass reads as "what the
    provider last did" became a note about our own gate. Within an hour the detail was a
    chain of echoes and the real fact — how much RAM was free at the last genuine try — was
    gone. A block must therefore change nothing about the provider.
    """
    client = ScriptedClient()
    gate = build_gateway(settings, conn, client)
    stamp_state(conn, FREE_BUT_QUEUED, "last real attempt at X: deferred — only 241 MB free")
    before = provider_row(conn)

    result = gate.generate(request())

    assert result.status == STATUS_DEFERRED
    assert client.calls == [], "a blocked provider must not be asked"
    assert result.reached is False
    after = provider_row(conn)
    assert after["state"] == before["state"]
    assert after["detail"] == before["detail"], "the gate overwrote the last real observation"
    assert after["updated_at"] == before["updated_at"], "a block re-stamped the row as fresh"
    assert rows(conn, "provider_calls") == [], "provider_calls is the record of calls made"
    # The audit trail is not lost: agent_runs is where an attempt-that-did-not-happen lives.
    run = rows(conn, "agent_runs")[0]
    assert run["status"] == "deferred" and "FREE_BUT_QUEUED" in run["error"]
    gate.close()


def test_a_gate_timeout_is_not_recorded_as_an_attempt_either(settings, conn):
    """A second caller parked behind the model is not evidence about the model."""
    client = ScriptedClient(answer(), answer())
    gate = build_gateway(settings, conn, client, queue_wait_seconds=0.05)
    stamp_state(conn, FREE_AND_AVAILABLE, "probed")

    holding = threading.Event()
    release = threading.Event()

    def holder():
        gate._gate.acquire()
        holding.set()
        release.wait(5.0)
        gate._gate.release()

    thread = threading.Thread(target=holder, daemon=True)
    thread.start()
    assert holding.wait(5.0), "the holder never took the gate"
    try:
        result = gate.generate(request())
    finally:
        release.set()
        thread.join(5.0)

    assert result.status == STATUS_QUEUED
    assert result.cause == CAUSE_GATE_TIMEOUT
    assert result.reached is False
    assert client.calls == [], "the model was never asked"
    assert rows(conn, "provider_calls") == []
    assert gate.registry.state_of("ollama") == FREE_AND_AVAILABLE
    assert rows(conn, "jobs"), "the timed-out request is kept for a later pass"
    gate.close()


def test_a_measurement_made_at_the_transport_still_moves_the_state(settings, conn):
    """The counter-case, so promise 1 does not swallow the real signal.

    Low memory is measured on the way into the call, so it is an observation about this
    machine and it *should* latch the provider to queued — that is what keeps the next
    caller from loading a 5 GB model onto a laptop with 200 MB free.
    """
    client = ScriptedClient(InsufficientMemory("only 180 MB free, below the 256 MB floor"))
    gate = build_gateway(settings, conn, client)
    stamp_state(conn, FREE_AND_AVAILABLE, "probed")

    result = gate.generate(request())

    assert result.status == STATUS_DEFERRED
    assert result.reached is True
    assert gate.registry.state_of("ollama") == FREE_BUT_QUEUED
    assert rows(conn, "provider_calls")[0]["status"] == "deferred"
    gate.close()


# --------------------------------------------------------------------------
# 2. a latched state reopens by itself
# --------------------------------------------------------------------------


def test_a_stale_queued_state_is_reprobed_and_the_call_proceeds(settings, conn):
    """Nothing else in the scheduled path ever re-probes ollama, so the gate has to."""
    seen: list[str] = []

    def probe_ready():
        seen.append("probe")
        return probe(FREE_AND_AVAILABLE, "127.0.0.1:11434 answered with 1 model; 2400 MB free")

    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, state_probe=probe_ready)
    stamp_state(
        conn, FREE_BUT_QUEUED, "last real attempt at X: deferred — only 241 MB free",
        updated_at=LONG_AGO,
    )

    result = gate.generate(request())

    assert seen == ["probe"]
    assert result.status == STATUS_OK, "an idle machine must not stay locked out"
    assert client.calls, "the model was finally asked"
    assert gate.registry.state_of("ollama") == FREE_AND_AVAILABLE
    # The probe's words were then superseded by a genuine call, which is the point: the row
    # ends up describing something that actually happened, not an echo of our own block.
    detail = str(provider_row(conn)["detail"])
    assert "last real attempt at X" not in detail, "the echo chain survived the repair"
    assert len(rows(conn, "provider_calls")) == 1, "one genuine call, one ledger row"
    gate.close()


def test_a_fresh_queued_state_is_not_reprobed_on_every_call(settings, conn):
    """The gate is on the hot path; a probe per call would be a socket per call."""
    calls: list[int] = []

    def probe_queued():
        calls.append(1)
        return probe(FREE_BUT_QUEUED, "still short on RAM")

    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, state_probe=probe_queued)
    stamp_state(conn, FREE_BUT_QUEUED, "genuine deferral")

    for _ in range(3):
        assert gate.generate(request()).status == STATUS_DEFERRED

    assert calls == [], "the state was written seconds ago; nothing to re-learn"
    assert client.calls == []
    gate.close()


def test_building_a_gateway_does_not_make_a_latched_provider_look_fresh(settings, conn):
    """``registry.sync()`` used to re-stamp every row to *now*, and a pass starts with it.

    The staleness test above compares ``providers.updated_at`` with the retry interval, so a
    bookkeeping write to that same column resets the clock every time. ``gateway_for()`` calls
    ``sync()`` on a process's first gateway, which is once per pass, at its start — so a pass
    could never find a latch old enough to reopen, however long the machine had been gated.
    This is the shape measured on a copy at 14:32Z on 2026-12-12: state stamped ``12:42:10Z`` by
    the last real attempt, ``updated_at`` stamped minutes ago with no socket opened. It is why
    #102's first fix needed a second one: refusing to record a block as an attempt does not help
    a pass that cannot reach the code that expires the latch.
    """
    calls: list[int] = []

    def probe_free():
        calls.append(1)
        return probe(FREE_AND_AVAILABLE, "http://localhost:11434 answering; 2613 MB free")

    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, state_probe=probe_free)
    stamp_state(conn, FREE_BUT_QUEUED, "last real attempt ages ago", updated_at=LONG_AGO)

    gate.registry.sync()
    row = provider_row(conn)
    assert row["state"] == FREE_BUT_QUEUED, "a sync is not a verdict"
    assert row["updated_at"] == LONG_AGO, "and it must not pretend to be a fresh observation"

    # And because the age survived, the next call re-derives the state and goes through.
    assert gate.generate(request()).status == STATUS_OK
    assert calls == [1]
    assert provider_row(conn)["state"] == FREE_AND_AVAILABLE
    gate.close()


def test_a_reprobe_happens_once_per_interval_not_once_per_call(settings, conn):
    """Two calls after a stale latch: one probe, and the second trusts what it wrote."""
    hits: list[int] = []

    def probe_ready():
        hits.append(1)
        return probe(FREE_AND_AVAILABLE, "re-probed")

    client = ScriptedClient(answer(), answer())
    gate = build_gateway(settings, conn, client, state_probe=probe_ready)
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    assert gate.generate(request()).status == STATUS_OK
    assert gate.generate(request()).status == STATUS_OK

    assert hits == [1], "the second call must not open another socket"
    assert len(client.calls) == 2
    gate.close()


def test_a_latch_the_gate_lifts_says_so_in_the_run_log(settings, conn):
    """The reopen has to be readable without reconstructing it from the ledger.

    Proving #111 on the live machine meant noticing that two calls had reached the model and
    reasoning backwards to "the gate must have opened", because ``_refresh_stale_state`` wrote
    nothing and ``providers.detail`` had already been overwritten by the next call. A state the
    gate itself changed is now one line in ``ai.log``.
    """
    client = ScriptedClient(answer(), answer())
    gate = build_gateway(
        settings,
        conn,
        client,
        state_probe=lambda: probe(FREE_AND_AVAILABLE, "2,417 MB free, server answering"),
    )
    stamp_state(
        conn,
        FREE_BUT_QUEUED,
        "last real attempt at X: deferred — only 241 MB free",
        updated_at=LONG_AGO,
    )

    assert gate.generate(request()).status == STATUS_OK
    assert gate.registry.state_of("ollama") == FREE_AND_AVAILABLE

    text = (settings.logs_root / "ai.log").read_text(encoding="utf-8")
    assert "provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)" in text
    # Nothing else about the transition is durable: the row's detail is the *next* thing to
    # overwrite it, which is exactly why the log line exists.
    assert "ok" in provider_row(conn)["detail"]
    gate.close()


def test_a_refresh_that_moves_nothing_writes_no_line(settings, conn):
    """No news is silence: a re-probe that confirms the latch adds nothing to the log."""
    client = ScriptedClient()
    gate = build_gateway(
        settings,
        conn,
        client,
        state_probe=lambda: probe(FREE_BUT_QUEUED, "still only 241 MB free"),
    )
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    result = gate.generate(request())

    assert result.status == STATUS_DEFERRED
    assert gate.registry.state_of("ollama") == FREE_BUT_QUEUED
    log = settings.logs_root / "ai.log"
    assert not log.exists() or "gate refresh" not in log.read_text(encoding="utf-8")
    gate.close()


def test_a_release_that_bought_a_call_says_so_in_the_run_log(settings, conn):
    """#123's other half: a call that took 40 s longer than the benchmark is an event.

    A refusal already names its reason in ``agent_runs.error``. A recovery looks like
    nothing at all — the model simply had to be loaded again — so the one durable trace
    of "the gate released the weights and the brief went ahead" is this line.
    """
    recovered = answer()
    recovered.metrics["model_released_for_ram"] = {
        "released": True,
        "before_mb": 168.0,
        "after_mb": 5152.0,
        "floor": 1500,
        "waited_seconds": 0.0,
    }
    client = ScriptedClient(recovered, recovered)
    gate = build_gateway(
        settings,
        conn,
        client,
        state_probe=lambda: probe(FREE_AND_AVAILABLE, "server answering"),
    )
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    assert gate.generate(request()).status == STATUS_OK

    text = (settings.logs_root / "ai.log").read_text(encoding="utf-8")
    assert "model released for RAM: 168.0 -> 5152.0 MB free" in text
    assert "load floor 1500 MB" in text
    gate.close()


def test_an_ordinary_call_writes_no_release_line(settings, conn):
    """The line is about a release, so a call that never needed one stays silent."""
    client = ScriptedClient(answer(), answer())
    gate = build_gateway(
        settings,
        conn,
        client,
        state_probe=lambda: probe(FREE_AND_AVAILABLE, "server answering"),
    )
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    assert gate.generate(request()).status == STATUS_OK
    log = settings.logs_root / "ai.log"
    assert not log.exists() or "model released" not in log.read_text(encoding="utf-8")
    gate.close()


def test_a_log_write_that_fails_cannot_stop_the_call(settings, conn, monkeypatch):
    """The line is a diagnostic, so a filesystem that says no must be survivable.

    ``append_log`` is reached through the module the gateway imported it into, which is the
    only place a failure can be injected without changing what the refresh path does.
    """
    from lexbrief.ai import gateway as gateway_module

    def refuse(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(gateway_module, "append_log", refuse)
    client = ScriptedClient(answer(), answer())
    gate = build_gateway(
        settings, conn, client, state_probe=lambda: probe(FREE_AND_AVAILABLE, "recovered")
    )
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    assert gate.generate(request()).status == STATUS_OK
    assert gate.registry.state_of("ollama") == FREE_AND_AVAILABLE
    gate.close()


def test_a_stale_state_that_a_probe_confirms_stays_blocked(settings, conn):
    """Re-probing is not optimism: a provider that is still busy stays gated."""
    client = ScriptedClient()
    gate = build_gateway(
        settings, conn, client,
        state_probe=lambda: probe(TEMPORARILY_UNAVAILABLE, "127.0.0.1:11434 did not answer"),
    )
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    result = gate.generate(request())

    assert result.status in (STATUS_DEFERRED, STATUS_UNAVAILABLE)
    assert client.calls == []
    assert gate.registry.state_of("ollama") == TEMPORARILY_UNAVAILABLE
    assert "did not answer" in str(provider_row(conn)["detail"])
    # The probe measured a problem, which is a real observation; the gate block that follows
    # it is not, so the call ledger stays empty either way.
    assert rows(conn, "provider_calls") == []
    gate.close()


def test_a_probe_that_throws_leaves_the_decision_as_it_found_it(settings, conn):
    def explode():
        raise OSError("probe cannot read the machine")

    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, state_probe=explode)
    stamp_state(conn, FREE_BUT_QUEUED, "echo", updated_at=LONG_AGO)

    result = gate.generate(request())

    assert result.status == STATUS_DEFERRED and client.calls == []
    assert gate.registry.state_of("ollama") == FREE_BUT_QUEUED
    gate.close()


def test_the_default_probe_is_local_only(settings):
    """The refresh path may look at this machine; it may never reach a metered host."""
    import inspect

    from lexbrief.ai import gateway as gateway_module

    refresh = inspect.getsource(gateway_module.ModelGateway._refresh_stale_state)
    assert "MODEL_PROVIDER" in refresh, "only the model route is re-derivable here"
    assert "QUEUED_STATES" in refresh, "an available or manual row must not be churned"
    assert "retry_in_minutes" in refresh, "the whole point is one probe per interval"
    assert "except Exception" in refresh, "a probe that cannot answer is not a verdict"

    default = inspect.getsource(gateway_module.ModelGateway._default_state_probe)
    assert "allow_network=False" in default, default


# --------------------------------------------------------------------------
# 3+4. a deferral does not retire a story, and parks one row
# --------------------------------------------------------------------------


def _article(article_id: str, url: str, title: str, text: str, source: str) -> dict[str, Any]:
    return {
        "article_id": article_id,
        "source": source,
        "domain": "law",
        "url": url,
        "canonical_url": url,
        "title": title,
        "author": "Reporter",
        "published_at": "2026-11-05T05:20:12+00:00",
        "summary": title,
        "cleaned_text": text,
        "content_hash": content_hash(text),
        "content_chars": len(text),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _event(repo: Repository, *, event_id: str, title: str, article: dict[str, Any]) -> None:
    repo.insert_article(article)
    repo.create_event(
        event_id=event_id, domain="law", title=title,
        event_date=article["published_at"], now=NOW,
    )
    repo.attach_article(event_id=event_id, article=article, similarity=1.0, now=NOW)


def _repo_with_events(tmp_path, *extra: tuple[str, str]) -> Repository:
    """One pending event per ``(event_id, title)`` in ``extra``; ``evt_1`` is always there."""
    repo = Repository(connect(tmp_path / "test.db"))
    _event(
        repo, event_id="evt_1", title="Delhi Court grants bail",
        article=_article("a1", "https://x/1", "Delhi Court grants bail in a criminal case",
                         "The Delhi Court granted bail on Thursday. " * 40, "livelaw"),
    )
    for index, (event_id, title) in enumerate(extra, start=2):
        _event(
            repo, event_id=event_id, title=title,
            article=_article(f"a{index}", f"https://x/{index}", title,
                             f"The court dealt with {title} on Friday. " * 40, "liveindia"),
        )
    return repo


def _repo_with_event(tmp_path) -> Repository:
    return _repo_with_events(tmp_path)


def _settings_for(tmp_path) -> Settings:
    return dataclasses.replace(
        Settings.from_env(),
        data_root=tmp_path,
        database_file=tmp_path / "test.db",
        logs_root=tmp_path / "logs",
        reports_root=tmp_path / "reports",
    )


def test_a_deferred_brief_leaves_the_event_pending_and_writes_no_error_brief(tmp_path):
    """The quiet data loss this task found.

    ``GatewayDeferred`` subclasses ``OllamaError`` on purpose, and the generator's
    ``except (OllamaError, ValueError, InvalidModelOutput)`` branch ends in
    ``_store_failure``, which writes an ``error`` brief *and* marks the event ``failed``.
    Pending selection reads ``status='pending'``, so one laptop being busy retired the
    story for good. Two events were burned this way on 2026-12-12 (``brf_c00bcc3b45d9``,
    ``brf_8c78e4c5c847``) while the model sat idle.
    """
    repo = _repo_with_event(tmp_path)
    settings = _settings_for(tmp_path)
    client = DeferredClient()

    report = generate_pending(settings, repo, limit=1, client=client)

    assert report["deferred"] == 1
    assert report["failed"] == 0, "a deferral is not a failure"
    assert report["generated"] == 0
    assert report["aborted"], "the run has to say why it stopped"
    assert repo.get_event("evt_1")["status"] == "pending"
    assert repo.brief_for_event("evt_1") is None
    assert rows(repo.conn, "briefs") == []


def test_a_second_event_is_not_tried_after_a_deferral(tmp_path):
    """The reason is machine-wide, so a per-event retry loop would only repeat it."""
    repo = _repo_with_events(tmp_path, ("evt_2", "Bombay Court dismisses a petition"))
    settings = _settings_for(tmp_path)
    client = DeferredClient()

    report = generate_pending(settings, repo, limit=2, client=client)

    assert report["requested"] == 2
    assert report["deferred"] == 1, "the pass stopped at the first deferral"
    assert client.calls == 1, "the model was asked exactly once"
    assert repo.get_event("evt_2")["status"] == "pending"


def test_a_real_model_failure_still_retires_the_event(tmp_path):
    """Promise 3 must not become "nothing ever fails": a bad answer is a real outcome."""
    repo = _repo_with_event(tmp_path)
    settings = _settings_for(tmp_path)
    client = RudeClient()

    report = generate_pending(settings, repo, limit=1, client=client)

    assert report["failed"] == 1 and report["deferred"] == 0
    assert repo.get_event("evt_1")["status"] == "failed"
    brief = repo.brief_for_event("evt_1")
    assert brief is not None and brief["status"] == "error"


def test_two_deferrals_of_one_request_park_one_job_not_two(settings, conn):
    """The queue is a record, and a record that duplicates per attempt is a leak.

    The live install held 38 deferred rows with ``attempts = 0`` after 17 passes, because
    every parked call created a fresh job id. One request — same stage, same event — is one
    open row, re-queued with the backoff moved forward.
    """
    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, retry_in_minutes=30.0)
    stamp_state(conn, FREE_BUT_QUEUED, "busy")

    one = request("extraction", item_id="evt_1")
    gate.generate(one)
    first = rows(conn, "jobs")[0]
    gate.generate(request("extraction", item_id="evt_1"))
    again = rows(conn, "jobs")

    assert len(again) == 1, f"a parked request duplicated: {[j['job_id'] for j in again]}"
    assert again[0]["job_id"] == first["job_id"] == queue_job_id(one)
    assert again[0]["status"] == "deferred"
    assert again[0]["run_after"] >= first["run_after"], "the backoff must move, not stay due"
    assert json.loads(again[0]["payload_json"])["item_id"] == "evt_1"

    # Different work is different rows, and must not overwrite the parked request above.
    gate.generate(request("extraction", item_id="evt_2"))
    assert len(rows(conn, "jobs")) == 2
    gate.generate(request("brief", item_id="evt_1"))
    assert len(rows(conn, "jobs")) == 3
    gate.close()


def test_the_parked_job_id_is_stable_across_gateway_objects(settings, conn):
    """One request, two gateway objects, one queue row — the scheduled path rebuilds often."""
    one = request("brief", item_id="evt_9")
    assert queue_job_id(one) == queue_job_id(one)
    assert queue_job_id(one).startswith("job_model_")

    first = build_gateway(settings, conn, ScriptedClient())
    stamp_state(conn, FREE_BUT_QUEUED, "busy")
    first.generate(one)
    before = rows(conn, "jobs")[0]["job_id"]

    second = build_gateway(settings, conn, ScriptedClient())
    stamp_state(conn, FREE_BUT_QUEUED, "busy")
    second.generate(one)

    assert len(rows(conn, "jobs")) == 1, "a rebuilt gateway added a row for the same request"
    assert rows(conn, "jobs")[0]["job_id"] == before == queue_job_id(one)
    first.close()
    second.close()


def test_a_requeued_job_keeps_the_backoff_it_was_given(settings, conn):
    """``create`` over an existing id must not reset the row to "due right now"."""
    client = ScriptedClient()
    gate = build_gateway(settings, conn, client, retry_in_minutes=30.0)
    stamp_state(conn, FREE_BUT_QUEUED, "busy")
    req = request("extraction", item_id="evt_1")

    gate.generate(req)
    run_after = rows(conn, "jobs")[0]["run_after"]
    assert run_after > utc_now(), "a parked job is not due"
    store = JobStore(conn)
    assert store.due(kind=req.kind) == [], "the parked job was handed straight back"

    gate.generate(req)
    assert rows(conn, "jobs")[0]["run_after"] >= run_after
    gate.close()


# --------------------------------------------------------------------------
# 5. a failed run row names why
# --------------------------------------------------------------------------


def _brief_report(deferred: int = 0, failed: int = 0, generated: int = 0) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    if deferred:
        events.append(
            {"event_id": "evt_a", "status": "deferred", "error": "ollama is FREE_BUT_QUEUED"}
        )
    if failed:
        events.append({"event_id": "evt_b", "status": "failed", "error": "ValueError: bad json"})
    if generated:
        events.append({"event_id": "evt_c", "status": "ok", "error": ""})
    return {
        "limit": 5,
        "requested": deferred + failed + generated,
        "generated": generated,
        "skipped": 0,
        "failed": failed,
        "deferred": deferred,
        "skipped_low_ram": 0,
        "aborted": "ollama is FREE_BUT_QUEUED" if deferred else "",
        "events": events,
        "prompt_versions": {"extraction": "x", "brief": "y"},
    }


def test_a_run_that_defers_names_the_deferral(settings, conn):
    """The scheduled path had one message source, and it was the wrong one."""
    from lexbrief import orchestrator

    report = orchestrator._new_report("run_test")
    stage = report["stages"]["briefs"]
    orchestrator._record_briefs(report, stage, _brief_report(deferred=2), started=time.monotonic())

    assert stage["status"] == "deferred"
    assert stage["deferred"] == 2
    assert stage["deferred_reason"] == "ollama is FREE_BUT_QUEUED"
    assert report["attention"] is True, "a deferred pass is a morning-check item"
    line = "; ".join(report["errors"])
    assert "2 event(s) stayed pending" in line and "the model was not asked" in line
    assert "FREE_BUT_QUEUED" in line
    assert orchestrator._overall_status(report) == "partial"


def test_a_partial_pass_reports_both_the_work_and_the_deferral(settings, conn):
    from lexbrief import orchestrator

    report = orchestrator._new_report("run_test")
    orchestrator._record_briefs(
        report, report["stages"]["briefs"],
        _brief_report(deferred=1, generated=2), started=time.monotonic(),
    )

    assert report["stages"]["briefs"]["status"] == "partial"
    assert report["stages"]["briefs"]["generated"] == 2
    assert any("stayed pending" in line for line in report["errors"])


def test_a_run_that_fails_names_each_failed_event(settings, conn):
    """The operator-facing hole: ``status='failed'`` with ``error=''``.

    Eleven run rows on this install said ``failed`` and offered nothing, because the
    briefs stage derived its status from the *counts* returned by ``generate_pending``
    while the reasons lived in ``report["stages"]["briefs"]["events"]`` — which the run
    row never reads.
    """
    from lexbrief import orchestrator

    report = orchestrator._new_report("run_test")
    orchestrator._record_briefs(
        report, report["stages"]["briefs"], _brief_report(failed=1), started=time.monotonic()
    )

    assert report["stages"]["briefs"]["status"] == "failed"
    line = "; ".join(report["errors"])
    assert "1 event(s) failed" in line and "evt_b" in line and "bad json" in line


def test_a_hard_failure_with_no_per_event_reason_still_says_something(settings, conn):
    """The invariant guard, for the case where even the generator was silent."""
    from lexbrief import orchestrator

    report = orchestrator._new_report("run_test")
    report["stages"]["scrape"] = orchestrator._stage("ok")
    report["stages"]["briefs"] = orchestrator._stage(
        "failed", requested=2, generated=0, failed=2, events=[]
    )
    report["status"] = orchestrator._overall_status(report)
    orchestrator._ensure_a_failure_has_a_reason(report)

    assert report["status"] == "failed"
    assert report["errors"], "the run row would otherwise read as an empty string"
    assert "no reason" in report["errors"][0]


def test_a_clean_run_is_left_alone_by_the_guard(settings, conn):
    from lexbrief import orchestrator

    report = orchestrator._new_report("run_test")
    for name in orchestrator.REPORT_STAGES:
        report["stages"][name] = orchestrator._stage("ok")
    report["status"] = orchestrator._overall_status(report)
    orchestrator._ensure_a_failure_has_a_reason(report)

    assert report["status"] == "ok"
    assert report["errors"] == []


def test_the_run_row_written_by_a_pass_is_the_reason_the_screen_showed(settings, conn):
    """The report file, the screen and the database must not tell three stories."""
    from lexbrief import orchestrator

    repo = Repository(conn)
    repo.start_run("run_x", "run-journalist", NOW)
    report = orchestrator._new_report("run_x")
    orchestrator._record_briefs(
        report, report["stages"]["briefs"], _brief_report(failed=1, generated=1),
        started=time.monotonic(),
    )
    report["status"] = orchestrator._overall_status(report)
    orchestrator._ensure_a_failure_has_a_reason(report)
    repo.finish_run(
        "run_x",
        status=report["status"],
        stats={"stages": {n: s["status"] for n, s in report["stages"].items()},
               "errors": report["errors"]},
        error="; ".join(report["errors"]),
        finished_at=NOW,
    )

    row = dict(conn.execute("SELECT * FROM runs WHERE run_id='run_x'").fetchone())
    assert row["error"], "a failed run with an empty error column is undiagnosable"
    assert "bad json" in row["error"]
    assert json.loads(row["stats_json"])["errors"] == report["errors"]


def test_the_cli_error_line_is_never_blank_for_a_bad_pass(settings, conn):
    """``generate-briefs`` on its own wrote the same empty column for the same reason."""
    from lexbrief import pipeline_cli

    deferred = _brief_report(deferred=1)
    status = pipeline_cli._generate_status(deferred)
    assert status == "deferred", "a deferral is not a failure and not a partial"
    line = pipeline_cli._generate_error_line(deferred, status)
    assert "1 event(s) stayed pending" in line and "FREE_BUT_QUEUED" in line

    silent = _brief_report()
    silent["events"] = []
    silent["failed"] = 3
    line = pipeline_cli._generate_error_line(silent, "failed")
    assert line.strip() and "no reason recorded" in line, line

    assert pipeline_cli._generate_error_line(_brief_report(generated=2), "ok") == ""


# --------------------------------------------------------------------------
# 6. the renderer dies mid-write
# --------------------------------------------------------------------------


def png_bytes(width: int = 8, height: int = 8) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(width * 3) for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def conn_for(settings: Settings) -> sqlite3.Connection:
    return connect(settings.database_file)


def test_a_kill_between_the_first_byte_and_the_rename_leaves_no_card(
    settings, monkeypatch
):
    """Half a PNG must not become an asset, and the retry has to finish it.

    The real death is *inside* :func:`render._atomic_write` — the ``.part`` file is open, the
    bytes are half-written, the rename never happens. Injecting the failure there is the only
    way to test what the operating system actually leaves behind.
    """
    from lexbrief.creative import library, render

    target = library.media_root(settings) / "cards" / "card.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_name(target.name + ".part")
    real_write = render._atomic_write
    writes = {"n": 0}

    def killed_mid_write(path, payload):
        writes["n"] += 1
        if writes["n"] == 1:
            Path(str(path) + ".part").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
            raise OSError("process killed mid-write")
        real_write(path, payload)

    def shot(*args):
        return png_bytes(40, 20)

    monkeypatch.setattr(render, "_atomic_write", killed_mid_write)

    # The screenshot seam launches no browser, so the browser RAM floor does not apply here:
    # without min_free_mb=0 a host under memory pressure would defer these calls mid-suite.
    first = render.render_svg(
        SVG, target, width=40, height=20, settings=settings, screenshot=shot,
        min_free_mb=0, use_lock=False,
    )

    assert first.status == render.STATUS_FAILED
    assert "could not write" in first.detail
    assert not target.exists(), "a partial file was published under the real name"
    assert scratch.is_file(), "the scratch file is allowed to survive a kill"
    # Nothing about the survivor may be describable as a card.
    assert render.image_facts_from_bytes(scratch.read_bytes()) == (0, 0)
    assert library.measure(scratch)["width"] == 0
    connection = conn_for(settings)
    with pytest.raises(library.LibraryError):
        library.register_asset(connection, target, item_id="itm_1", role="card")

    second = render.render_svg(
        SVG, target, width=40, height=20, settings=settings, screenshot=shot,
        min_free_mb=0, use_lock=False,
    )

    assert second.status == render.STATUS_READY, "the retry did not complete the file"
    assert target.read_bytes() == png_bytes(40, 20)
    assert second.width == 40 and second.height == 20
    assert not scratch.exists()
    connection.close()


def test_the_library_never_offers_a_scratch_file_as_work(settings):
    """``data/media`` is surveyed for untracked files; a ``.part`` is not a file yet."""
    from lexbrief.creative import library

    root = library.media_root(settings) / "cards"
    root.mkdir(parents=True, exist_ok=True)
    (root / "card.png.part").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")

    connection = conn_for(settings)
    survey = library.untracked_files(connection, settings=settings)
    assert survey["files"] == [], "a half-written render was offered as work"
    assert survey["count"] == 0

    (root / "card.png").write_bytes(png_bytes(40, 20))
    survey = library.untracked_files(connection, settings=settings)
    assert survey["count"] == 1, survey
    assert survey["files"][0]["path"].endswith("card.png")
    connection.close()


def test_a_png_that_is_not_what_was_asked_for_is_refused_before_it_is_written(
    tmp_path, settings
):
    """A size lie is the same class of failure: the file exists, the promise is false."""
    from lexbrief.creative import render

    target = tmp_path / "out.png"
    result = render.render_svg(
        SVG, target, width=40, height=20, settings=settings,
        screenshot=lambda *a: png_bytes(7, 7), min_free_mb=0, use_lock=False,
    )
    assert result.status == render.STATUS_FAILED
    assert not target.exists()
    assert "measures 7x7" in result.detail


def test_bytes_that_are_not_a_png_at_all_are_refused(tmp_path, settings):
    from lexbrief.creative import render

    target = tmp_path / "out.png"
    result = render.render_svg(
        SVG, target, width=40, height=20, settings=settings,
        screenshot=lambda *a: b"GIF89a" + b"\x00" * 40, min_free_mb=0, use_lock=False,
    )
    assert result.status == render.STATUS_FAILED
    assert "not a PNG" in result.detail
    assert not target.exists()


def test_an_exhausted_laptop_defers_the_render_instead_of_breaking_it(
    tmp_path, settings, monkeypatch
):
    """An out-of-memory machine has not produced a bad card; it has produced none, for now."""
    from lexbrief.creative import render

    monkeypatch.setattr(render, "_free_mb", lambda: 5.0)
    target = tmp_path / "out.png"
    result = render.render_svg(
        SVG, target, width=40, height=20, settings=settings,
        screenshot=lambda *a: png_bytes(40, 20), min_free_mb=256, use_lock=False,
    )
    assert result.status == render.STATUS_DEFERRED
    assert "below the 256 MB floor" in result.detail
    assert not target.exists()


# --------------------------------------------------------------------------
# 7. the ledger dies halfway
# --------------------------------------------------------------------------


def _seed_ledger(conn: sqlite3.Connection) -> None:
    """One event, one stored article behind it, and the content item claims attach to."""
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_1', 'courts', ?, '2026-12-11', 1, 'briefed',"
        " ?, ?)",
        (SOURCE_TITLE, NOW, NOW),
    )
    conn.execute(
        """
        INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,
            content_hash, content_chars, ingested_at, summary, fetched_at, published_at)
        VALUES ('art_1', 'pti', 'courts', ?, ?, ?, ?, ?, ?, '', ?,
            '2026-12-11T08:00:00+00:00')
        """,
        (SOURCE_URL, SOURCE_TITLE, BODY, content_hash(BODY), len(BODY), NOW, NOW),
    )
    conn.execute(
        "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
        " added_at) VALUES ('evt_1', 'art_1', ?, 'pti', ?, 0.9, ?)",
        (SOURCE_URL, SOURCE_TITLE, NOW),
    )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, event_id, created_at,"
        " updated_at) VALUES ('itm_1', 'brief', 'courts', ?, 'evt_1', ?, ?)",
        (SOURCE_TITLE, NOW, NOW),
    )
    conn.commit()


def _ledger(conn: sqlite3.Connection):
    from lexbrief.evidence import ledger as evidence

    _seed_ledger(conn)
    book = evidence.EvidenceLedger(conn, now=NOW)
    claim = book.add_claim(item_id="itm_1", text=QUOTE_CLAIM, kind="quote")
    return evidence, book, str(claim["claim_id"])


def test_a_ledger_write_that_dies_mid_verify_is_healed_by_the_same_call(conn):
    """Autocommit means no rollback, so recovery has to be idempotent instead.

    ``verify_claim`` links first and updates the claim's own status last. A process killed
    between the two leaves a citation and a link with nothing on the claim to show for them.
    The next call must reach the same place — not add a second link.
    """
    evidence, book, claim_id = _ledger(conn)
    real_link = book.link

    def dying_link(**kwargs):
        real_link(**kwargs)
        raise OSError("killed after the first link")

    book.link = dying_link
    with pytest.raises(OSError):
        book.verify_claim(claim_id)

    half = book.claim(claim_id)
    assert half["status"] == evidence.STATUS_UNVERIFIED, "the status must not be half-written"
    assert len(book.links_for(claim_id)) == 1

    book.link = real_link
    again = book.verify_claim(claim_id)

    assert again["status"] != evidence.STATUS_UNVERIFIED, "the same call has to finish the job"
    assert len(again["linked"]) == 1
    assert len(book.links_for(claim_id)) == 1, "recovery doubled the ledger"

    third = book.verify_claim(claim_id)
    assert third["status"] == again["status"]
    assert len(book.links_for(claim_id)) == 1


def test_a_kill_before_any_link_leaves_the_claim_exactly_as_it_was(conn):
    """The other half: a death that wrote nothing must not have written a *fake* something."""
    evidence, book, claim_id = _ledger(conn)

    def dying_link(**kwargs):
        raise OSError("killed before the link")

    book.link = dying_link
    with pytest.raises(OSError):
        book.verify_claim(claim_id)

    assert book.claim(claim_id)["status"] == evidence.STATUS_UNVERIFIED
    assert book.links_for(claim_id) == []
    # The citation is written before the link, so it survives — and it is honest about being
    # only a source record, not a claim that has been checked.
    assert conn.execute("SELECT COUNT(*) AS n FROM citations").fetchone()["n"] == 1


# --------------------------------------------------------------------------
# maintenance: the history this bug already wrote
# --------------------------------------------------------------------------


def _burned_repo(tmp_path) -> Repository:
    """One event retired on 2026-12-12 by a deferral rather than by the model."""
    repo = _repo_with_event(tmp_path)
    repo.upsert_brief(
        {
            "brief_id": "brf_burned",
            "event_id": "evt_1",
            "model": "deepseek-r1:latest",
            "prompt_version": "x+y",
            "status": "error",
            "error": "GatewayDeferred: ollama is FREE_BUT_QUEUED: last real attempt at X",
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    repo.mark_event("evt_1", "failed", now=NOW)
    return repo


def _burned_and_broken(tmp_path) -> Repository:
    """Two retired events: one a deferral, one a genuine model failure."""
    repo = _burned_repo(tmp_path)
    _event(
        repo, event_id="evt_2", title="Madras Court adjourns the matter",
        article=_article("a2", "https://x/2", "Madras Court adjourns the matter",
                         "The court dealt with the Madras adjournment on Monday. " * 40,
                         "liveindia"),
    )
    repo.upsert_brief(
        {
            "brief_id": "brf_bad",
            "event_id": "evt_2",
            "model": "deepseek-r1:latest",
            "prompt_version": "x+y",
            "status": "error",
            "error": "InvalidModelOutput: brief returned no headline",
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    repo.mark_event("evt_2", "failed", now=NOW)
    return repo


def test_maintenance_requeues_events_a_deferral_retired(tmp_path):
    repo = _burned_repo(tmp_path)
    assert repo.get_event("evt_1")["status"] == "failed"
    assert [r["event_id"] for r in events_a_deferral_retired(repo)] == ["evt_1"]

    dry = reconcile_burned_events(repo, apply=False)
    assert dry["checked"] == 1 and dry["requeued"] == 0
    assert repo.get_event("evt_1")["status"] == "failed", "a dry run writes nothing"
    assert repo.brief_for_event("evt_1") is not None

    report = reconcile_burned_events(repo, apply=True)
    assert report["requeued"] == 1 and report["briefs_removed"] == 1
    assert repo.get_event("evt_1")["status"] == "pending"
    assert repo.brief_for_event("evt_1") is None, "a placeholder is not a brief"
    assert report["notes"], "the repair says what it undid"


def test_maintenance_leaves_a_genuine_model_failure_alone(tmp_path):
    """The line this function walks: "the model answered badly" is a real outcome."""
    repo = _burned_and_broken(tmp_path)

    report = reconcile_burned_events(repo, apply=True)

    assert report["checked"] == 1, "only the deferral-retired event is a candidate"
    assert report["event_ids"] == ["evt_1"]
    assert repo.get_event("evt_1")["status"] == "pending"
    assert repo.get_event("evt_2")["status"] == "failed", "a real failure stays retired"
    assert repo.brief_for_event("evt_2")["error"].startswith("InvalidModelOutput")


def test_an_ok_brief_on_a_failed_event_is_never_touched(tmp_path):
    """A written brief is the newest word, whatever the event's status says."""
    repo = _burned_repo(tmp_path)
    repo.conn.execute(
        "UPDATE briefs SET status = 'ok', error = '', headline = 'Delhi Court grants bail',"
        " updated_at = ? WHERE brief_id = 'brf_burned'",
        (later(5),),
    )
    repo.conn.commit()

    report = reconcile_burned_events(repo, apply=True)

    assert report["checked"] == 0 and report["requeued"] == 0
    assert repo.get_event("evt_1")["status"] == "failed"
    assert repo.brief_for_event("evt_1")["status"] == "ok"


def test_the_repair_is_idempotent_and_runs_inside_maintenance(tmp_path, settings):
    repo = _burned_repo(tmp_path)
    once = reconcile_burned_events(repo, apply=True)
    twice = reconcile_burned_events(repo, apply=True)
    assert once["requeued"] == 1 and twice["requeued"] == 0 and twice["checked"] == 0

    report = run_maintenance(settings, repo)
    assert "events" in report, "run_maintenance has to do it, or history stays wrong"
    assert report["events"]["requeued"] == 0, "already repaired above"
    assert report["errors"] == []


def test_maintenance_reports_the_repair_it_would_make(tmp_path):
    """``--dry-run`` is how the owner finds out without losing the placeholder."""
    repo = _burned_repo(tmp_path)
    report = reconcile_burned_events(repo, apply=False)
    text = format_report({"events": report})

    assert "would return to pending" in text
    assert "evt_1" in text


def test_the_summary_lists_the_events_a_deferral_retired(tmp_path, settings):
    repo = _burned_and_broken(tmp_path)

    report = summarize(settings, repo)

    assert report["events"] is not None
    assert report["events"]["requeue_candidates"] == 1
    assert report["events"]["event_ids"] == ["evt_1"], "a real failure is not a candidate"
