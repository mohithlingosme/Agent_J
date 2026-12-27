"""R2: durable leases, idempotent claiming and the worker entry point (spec §5.7, §20.1).

These tests exercise the recovery promises of the cloud-execution phase on a temporary
database: two workers cannot lease one job, a dead worker's lease is recovered by the
next worker, a restart does not duplicate side effects, the job timeout fails the job
honestly, and the worker registry reports who is alive (FR-002, FR-003).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import publishing, schedules
from lexbrief.worker import (
    JobTimeout,
    drain_worker,
    list_workers,
    new_worker_id,
    register_worker,
    run_worker_once,
    touch_worker,
    worker_health,
)

NOW = "2026-12-17T08:00:00+00:00"
ONE_MINUTE_LATER = "2026-12-17T08:01:00+00:00"
TWO_MINUTES_LATER = "2026-12-17T08:02:00+00:00"


@pytest.fixture()
def db(tmp_path):
    connection = connect(tmp_path / "r2.db", shared=True)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    return Settings.from_env()


def _noop_handler(calls: dict):
    def handler(conn, job, **kwargs):
        calls.setdefault("jobs", []).append(job["job_id"])
        return {"outcome": "done", "job": job["job_id"]}

    return handler


# -- leases ------------------------------------------------------------------


def test_two_workers_racing_for_one_job_produce_one_lease(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "only once", job_id="j_one", run_after="", now=NOW)
    seen: dict = {}
    handler = _noop_handler(seen)
    first = run_worker_once(
        db, worker_id="wrk_a", kinds=["r2.test"], handlers={"r2.test": handler}, now=NOW
    )
    second = run_worker_once(
        db, worker_id="wrk_b", kinds=["r2.test"], handlers={"r2.test": handler}, now=NOW
    )
    assert first["claimed"] == "j_one"
    assert second["claimed"] is None
    assert second["outcome"] == "idle"
    assert seen["jobs"] == ["j_one"]
    row = store.get("j_one")
    assert row["status"] == "ok"
    assert row["attempts"] == 1
    assert row["lease_owner"] == ""
    assert row["lease_expires_at"] == ""
    assert row["heartbeat_at"] == ""


def test_claim_is_conditional_so_a_second_claim_loses(tmp_path) -> None:
    left = connect(tmp_path / "race.db")
    right = connect(tmp_path / "race.db")
    try:
        store_a, store_b = JobStore(left), JobStore(right)
        store_a.create("r2.test", "one", job_id="j_race", now=NOW)
        won = store_a.claim(worker="worker-a", kinds=["r2.test"], lease_seconds=60, now=NOW)
        lost = store_b.claim(worker="worker-b", kinds=["r2.test"], lease_seconds=60, now=NOW)
        assert won is not None and won["job_id"] == "j_race"
        assert lost is None
        row = store_b.get("j_race")
        assert row["status"] == "running"
        assert row["lease_owner"] == "worker-a"
        assert row["attempts"] == 1
    finally:
        left.close()
        right.close()


def test_lease_expires_and_another_worker_resumes(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "resume me", job_id="j_lease", now=NOW)
    claimed = store.claim(worker="worker-a", kinds=["r2.test"], lease_seconds=60, now=NOW)
    assert claimed["lease_expires_at"] == ONE_MINUTE_LATER
    # A heartbeat renews the lease without another worker being able to steal it.
    assert store.heartbeat("j_lease", worker="worker-a", lease_seconds=60, now="2026-12-17T08:00:30+00:00")
    assert store.heartbeat("j_lease", worker="worker-b", lease_seconds=60, now="2026-12-17T08:00:40+00:00") is False
    # At 08:01:10 the renewed lease is still valid (expires 08:01:30).
    assert store.recover_stale_leases(now="2026-12-17T08:01:10+00:00") == []
    row = store.get("j_lease")
    assert row["status"] == "running"
    assert row["lease_owner"] == "worker-a"

    # After it lapses, the next recovery requeues the row for any worker.
    recovered = store.recover_stale_leases(now=TWO_MINUTES_LATER)
    assert recovered == [
        {"job_id": "j_lease", "action": "requeued", "attempts": 1, "previous_owner": "worker-a"}
    ]
    row = store.get("j_lease")
    assert row["status"] == "queued"
    assert row["message"] == "requeued after lease expiry"
    assert row["lease_owner"] == ""
    assert row["lease_expires_at"] == ""
    assert row["heartbeat_at"] == ""
    assert row["started_at"] == ""
    resumed = store.claim(worker="worker-b", kinds=["r2.test"], lease_seconds=60, now="2026-12-17T08:02:01+00:00")
    assert resumed is not None
    assert resumed["lease_owner"] == "worker-b"
    assert resumed["attempts"] == 2


def test_lease_expiry_abandons_a_job_that_exhausted_max_attempts(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "bounded", job_id="j_bound", max_attempts=1, now=NOW)
    store.claim(worker="worker-a", kinds=["r2.test"], lease_seconds=60, now=NOW)
    recovered = store.recover_stale_leases(now=TWO_MINUTES_LATER)
    assert recovered == [
        {"job_id": "j_bound", "action": "abandoned", "attempts": 1, "previous_owner": "worker-a"}
    ]
    row = store.get("j_bound")
    assert row["status"] == "abandoned"
    assert "max_attempts=1" in row["error"]
    assert row["lease_owner"] == ""
    assert store.claim(worker="worker-b", kinds=["r2.test"], now=TWO_MINUTES_LATER) is None


def test_recover_ignores_jobs_without_an_expired_lease(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "future lease", job_id="j_future", now=NOW)
    store.create("r2.test", "legacy running", job_id="j_legacy", now=NOW)
    store.claim(worker="worker-a", kinds=["r2.test"], lease_seconds=3600, now=NOW)
    store.conn.execute(
        "UPDATE jobs SET status = 'running', lease_expires_at = '' WHERE job_id = 'j_legacy'"
    )
    assert store.recover_stale_leases(now=TWO_MINUTES_LATER) == []
    assert store.get("j_future")["status"] == "running"
    assert store.get("j_legacy")["status"] == "running"


def test_start_after_claim_is_not_a_second_attempt_and_keeps_the_lease(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "owned", job_id="j_owned", now=NOW)
    claimed = store.claim(worker="worker-a", kinds=["r2.test"], lease_seconds=120, now=NOW)
    assert claimed["attempts"] == 1
    assert claimed["lease_owner"] == "worker-a"
    # The publishing and schedule runners call start() after the worker has claimed.
    store.start("j_owned", worker="publisher", now=NOW)
    row = store.get("j_owned")
    assert row["status"] == "running"
    assert row["attempts"] == 1
    assert row["lease_owner"] == "worker-a", "start() must not steal a live lease"
    assert row["lease_expires_at"] == claimed["lease_expires_at"]
    store.finish("j_owned", "ok", now=NOW)
    done = store.get("j_owned")
    assert done["status"] == "ok"
    assert done["lease_owner"] == ""
    assert done["lease_expires_at"] == ""
    assert store.heartbeat("j_owned", worker="worker-a", now=NOW) is False


def test_idempotency_key_delivers_one_row_of_work(db) -> None:
    store = JobStore(db)
    first = store.create("r2.test", "first delivery", job_id="j_first", idempotency_key="deliver:pub_1", now=NOW)
    again = store.create("r2.test", "second delivery", job_id="j_second", idempotency_key="deliver:pub_1", now=NOW)
    assert first["job_id"] == "j_first"
    assert again["job_id"] == "j_first"
    assert again["title"] == "first delivery"
    assert store.counts() == {"queued": 1}
    # A row created without an explicit key uses its job id as the key.
    plain = store.create("r2.test", "plain", job_id="j_plain", now=NOW)
    assert plain["idempotency_key"] == "j_plain"


# -- worker entry point ------------------------------------------------------


def test_killed_worker_lease_expires_and_restart_does_not_duplicate_side_effects(db) -> None:
    store = JobStore(db)
    job = store.create(
        "r2.test",
        "deliver once",
        job_id="j_publish",
        idempotency_key="deliver:pub_42",
        now=NOW,
    )
    delivered: set[str] = set()

    def deliver(key: str) -> bool:
        if key in delivered:
            return False
        delivered.add(key)
        return True

    # Worker A claims the job, performs the side effect, then dies before finishing the row.
    claimed = store.claim(
        worker="worker-A", kinds=["r2.test"], lease_seconds=60, now=NOW
    )
    assert claimed["job_id"] == job["job_id"]
    assert deliver(claimed["idempotency_key"]) is True
    assert store.get("j_publish")["status"] == "running"

    def handler(_conn, claimed_job, **kwargs):
        fresh = deliver(claimed_job["idempotency_key"])
        return {"outcome": "published", "fresh": fresh}

    # The request is delivered again while the first row exists: the key maps to the same row.
    redelivered = store.create(
        "r2.test", "deliver once", job_id="j_publish_dup", idempotency_key="deliver:pub_42", now=NOW
    )
    assert redelivered["job_id"] == "j_publish"
    assert store.counts().get("queued", 0) == 0

    # Worker B starts after the lease lapsed: recovery requeues, then the handler runs again
    # and the idempotency key prevents a duplicate side effect.
    report = run_worker_once(
        db,
        worker_id="worker-B",
        kinds=["r2.test"],
        handlers={"r2.test": handler},
        lease_seconds=60,
        now=TWO_MINUTES_LATER,
    )
    assert report["recovered"] == [
        {"job_id": "j_publish", "action": "requeued", "attempts": 1, "previous_owner": "worker-A"}
    ]
    assert report["claimed"] == "j_publish"
    assert report["outcome"] == "ok"
    assert report["handler_outcome"] == "published"
    assert report["result"]["fresh"] is False
    assert report["attempts"] == 2
    assert delivered == {"deliver:pub_42"}, "the side effect happened exactly once"
    row = store.get("j_publish")
    assert row["status"] == "ok"
    assert row["lease_owner"] == ""


def test_a_failing_handler_marks_its_job_error_and_the_worker_keeps_going(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "bad", job_id="j_bad", now=NOW)
    store.create("r2.test", "good", job_id="j_good", now=NOW)

    def handler(_conn, job, **kwargs):
        if job["job_id"] == "j_bad":
            raise RuntimeError("upstream said no")
        return {"outcome": "done"}

    bad = run_worker_once(
        db, worker_id="wrk", kinds=["r2.test"], handlers={"r2.test": handler}, now=NOW
    )
    assert bad["claimed"] == "j_bad"
    assert bad["outcome"] == "error"
    assert "RuntimeError: upstream said no" in bad["error"]
    assert store.get("j_bad")["status"] == "error"
    assert store.get("j_bad")["lease_owner"] == ""
    good = run_worker_once(
        db, worker_id="wrk", kinds=["r2.test"], handlers={"r2.test": handler}, now=NOW
    )
    assert good["claimed"] == "j_good"
    assert good["outcome"] == "ok"
    assert store.get("j_good")["status"] == "ok"
    workers = {row["worker_id"]: row for row in list_workers(db)}
    assert workers["wrk"]["status"] == "idle"
    assert workers["wrk"]["detail"]["last_outcome"] == "ok"


def test_job_timeout_fails_the_job(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "slow", job_id="j_slow", timeout_seconds=5, now=NOW)
    base = datetime.fromisoformat(NOW)

    def handler(_conn, job, **kwargs):
        return {"outcome": "too late"}

    report = run_worker_once(
        db,
        worker_id="wrk",
        kinds=["r2.test"],
        handlers={"r2.test": handler},
        now=NOW,
        clock=lambda: base + timedelta(seconds=30),
    )
    assert report["outcome"] == "error"
    assert "timeout_seconds=5" in report["error"]
    row = store.get("j_slow")
    assert row["status"] == "error"
    assert "timeout_seconds=5" in row["error"]
    assert row["lease_owner"] == ""


def test_handler_heartbeat_raises_timeout_when_the_deadline_passed(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "slow", job_id="j_slow2", timeout_seconds=2, now=NOW)
    base = datetime.fromisoformat(NOW)
    ticks = iter([base, base + timedelta(seconds=10)])

    def handler(_conn, job, *, heartbeat, **kwargs):
        heartbeat(stage="probe")
        return {"outcome": "unreachable"}

    report = run_worker_once(
        db,
        worker_id="wrk",
        kinds=["r2.test"],
        handlers={"r2.test": handler},
        now=NOW,
        clock=lambda: next(ticks, base + timedelta(seconds=10)),
    )
    assert report["outcome"] == "error"
    assert store.get("j_slow2")["status"] == "error"
    assert JobTimeout.__name__ == "JobTimeout"


def test_drain_worker_empties_the_queue_and_marks_itself_stopped(db) -> None:
    store = JobStore(db)
    for index in range(2):
        store.create("r2.test", f"job {index}", job_id=f"j_d{index}", now=NOW)
    seen: dict = {}
    report = drain_worker(
        db,
        worker_id="wrk_drain",
        kinds=["r2.test"],
        handlers={"r2.test": _noop_handler(seen)},
        now=NOW,
    )
    assert report["processed"] == 2
    assert [item["claimed"] for item in report["results"]] == ["j_d0", "j_d1"]
    assert all(item["outcome"] == "ok" for item in report["results"])
    assert sorted(seen["jobs"]) == ["j_d0", "j_d1"]
    row = {item["worker_id"]: item for item in list_workers(db)}["wrk_drain"]
    assert row["status"] == "stopped"
    idle = run_worker_once(
        db, worker_id="wrk_drain", kinds=["r2.test"], handlers={"r2.test": _noop_handler({})}, now=NOW
    )
    assert idle["claimed"] is None
    assert idle["outcome"] == "idle"


def test_worker_without_a_handler_for_the_requested_kind_stays_idle(db) -> None:
    store = JobStore(db)
    store.create("r2.test", "unhandled", job_id="j_unhandled", now=NOW)
    report = run_worker_once(
        db, worker_id="wrk", kinds=["r2.test"], handlers={}, now=NOW
    )
    assert report["claimed"] is None
    assert report["outcome"] == "idle"
    assert "no handler" in report["note"]
    assert store.get("j_unhandled")["status"] == "queued"


# -- worker registry ---------------------------------------------------------


def test_worker_registry_and_health_report_alive_and_stale(db) -> None:
    register_worker(db, "wrk_alive", status="running", hostname="laptop", pid=101, now=NOW)
    register_worker(db, "wrk_dead", status="running", hostname="cloud", pid=202, now=NOW)
    register_worker(db, "wrk_stopped", status="stopped", hostname="cloud", pid=303, now=NOW)
    touch_worker(db, "wrk_alive", status="idle", detail={"last_kind": "r2.test"}, now="2026-12-17T08:05:00+00:00")
    health = worker_health(db, now="2026-12-17T08:10:00+00:00", stale_after_seconds=300)
    by_id = {row["worker_id"]: row for row in health["workers"]}
    assert health["count"] == 3
    assert health["alive"] == 1
    assert health["stale"] == ["wrk_dead"]
    assert by_id["wrk_alive"]["alive"] is True
    assert by_id["wrk_alive"]["detail"] == {"last_kind": "r2.test"}
    assert by_id["wrk_dead"]["alive"] is False
    assert by_id["wrk_stopped"]["alive"] is False
    assert health["checked_at"] == "2026-12-17T08:10:00+00:00"
    # Re-registering keeps the original started_at.
    again = register_worker(db, "wrk_alive", status="running", now="2026-12-17T08:11:00+00:00")
    assert again["started_at"] == NOW
    assert again["heartbeat_at"] == "2026-12-17T08:11:00+00:00"
    assert new_worker_id("wrk").startswith("wrk_")


# -- schedule catch-up and worker-driven schedules ---------------------------


def test_missed_occurrences_lists_every_elapsed_window() -> None:
    # 00:30 UTC is 06:00 IST.
    windows = schedules.missed_occurrences(
        "06:00",
        "Asia/Kolkata",
        scheduled_for="2026-12-17T00:30:00+00:00",
        now="2026-12-19T01:00:00+00:00",
    )
    assert windows == [
        "2026-12-17T00:30:00+00:00",
        "2026-12-18T00:30:00+00:00",
        "2026-12-19T00:30:00+00:00",
    ]
    assert schedules.missed_occurrences(
        "06:00",
        "Asia/Kolkata",
        scheduled_for="2026-12-17T00:30:00+00:00",
        now="2026-12-17T00:29:59+00:00",
    ) == []
    assert schedules.missed_occurrences(
        "06:00", "Asia/Kolkata", scheduled_for="not a date", now="2026-12-19T01:00:00+00:00"
    ) == []


def test_missed_schedule_is_caught_up_once_and_recorded(env) -> None:
    db = connect(env.database_file)
    try:
        adapter = publishing.MockAdapter(outcome="accepted")
        created = schedules.create_schedule(
            db,
            task="discovery",
            at_local="06:00",
            tz="Asia/Kolkata",
            input={"title": "Missed morning"},
            now="2026-12-17T00:15:00+00:00",
        )
        schedule_id = created["schedule"]["schedule_id"]
        # The PC was off for two days; the scheduler runs on 19 Dec at 06:30 IST.
        tick = schedules.run_due_schedules(
            db, settings=env, adapter=adapter, now="2026-12-19T01:00:00+00:00"
        )
        assert tick["processed"] == 1
        result = tick["results"][0]
        occurrence = result["occurrence"]
        assert occurrence["caught_up"] is True
        assert occurrence["missed_count"] == 2
        assert occurrence["scheduled_for"] == "2026-12-17T00:30:00+00:00"
        assert occurrence["missed"] == [
            "2026-12-18T00:30:00+00:00",
            "2026-12-19T00:30:00+00:00",
        ]
        assert result["outcome"] == "awaiting_approval"
        assert result["next_run_at"] == "2026-12-20T00:30:00+00:00"
        assert int(db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0]) == 1

        audit_rows = db.execute(
            "SELECT action, actor, detail_json FROM audit_logs"
            " WHERE entity_type = 'schedule' ORDER BY seq"
        ).fetchall()
        actions = [str(row[0]) for row in audit_rows]
        assert "schedule.catch_up" in actions
        catch_up = [row for row in audit_rows if row[0] == "schedule.catch_up"][-1]
        assert catch_up[1] == "system"
        detail = json.loads(catch_up[2])
        assert detail["missed_count"] == 2
        assert detail["scheduled_for"] == "2026-12-17T00:30:00+00:00"
        assert detail["missed"] == [
            "2026-12-18T00:30:00+00:00",
            "2026-12-19T00:30:00+00:00",
        ]
        assert detail["created"] is True
        ran = [row for row in audit_rows if row[0] == "schedule.ran"][-1]
        ran_detail = json.loads(ran[2])
        assert ran_detail["missed_count"] == 2
        assert ran_detail["caught_up"] is True
        assert labels_before_catch_up(actions)

        schedule = schedules.get_schedule(db, schedule_id)
        assert schedule["next_run_at"] == "2026-12-20T00:30:00+00:00"
        assert schedule["occurrences"] == 1
        assert schedule["last_occurrence"]["missed_count"] == 2
        # The tick at the same moment finds nothing else: the occurrence ran exactly once.
        again = schedules.run_due_schedules(
            db, settings=env, adapter=adapter, now="2026-12-19T01:00:00+00:00"
        )
        assert again["processed"] == 0
        assert int(db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0]) == 1
    finally:
        db.close()


def labels_before_catch_up(actions: list[str]) -> bool:
    return actions.index("schedule.catch_up") < len(actions) - 1 - actions[::-1].index("schedule.ran")


def test_worker_runs_a_due_schedule_and_duplicate_delivery_is_not_run_twice(env) -> None:
    db = connect(env.database_file)
    try:
        adapter = publishing.MockAdapter(outcome="accepted")
        schedules.create_schedule(
            db,
            task="discovery",
            at_local="06:00",
            tz="Asia/Kolkata",
            input={"title": "Worker-driven morning"},
            now="2026-12-17T00:15:00+00:00",
        )
        report = run_worker_once(
            db,
            settings=env,
            adapter=adapter,
            worker_id="wrk_sched",
            kinds=[schedules.SCHEDULE_JOB_KIND],
            now="2026-12-17T00:31:00+00:00",
        )
        assert report["claimed"] is not None
        assert report["kind"] == schedules.SCHEDULE_JOB_KIND
        assert report["handler_outcome"] == "awaiting_approval"
        assert report["result"]["next_run_at"] == "2026-12-18T00:30:00+00:00"
        job = JobStore(db).get(report["claimed"])
        assert job["status"] == "queued"
        assert job["run_after"] == "2026-12-18T00:30:00+00:00"
        assert job["lease_owner"] == ""
        assert job["attempts"] == 1
        assert int(db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0]) == 1
        assert int(db.execute("SELECT COUNT(*) FROM publications").fetchone()[0]) == 0
        assert len(adapter.sent) == 0

        # A duplicate delivery of the same tick finds no due lease.
        duplicate = run_worker_once(
            db,
            settings=env,
            adapter=adapter,
            worker_id="wrk_sched_2",
            kinds=[schedules.SCHEDULE_JOB_KIND],
            now="2026-12-17T00:31:00+00:00",
        )
        assert duplicate["claimed"] is None
        assert duplicate["outcome"] == "idle"
        assert int(db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0]) == 1
    finally:
        db.close()


def test_worker_cli_smoke_on_a_temporary_database(env, capsys) -> None:
    from lexbrief import worker

    assert worker.main(["--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["claimed"] is None
    assert first["outcome"] == "idle"
    assert first["worker_id"].startswith("wrk_")

    assert worker.main(["--json", "--worker-id", "wrk_cli"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["worker_id"] == "wrk_cli"
    assert second["outcome"] == "idle"
    probe = connect(env.database_file)
    try:
        workers = {row["worker_id"] for row in list_workers(probe)}
    finally:
        probe.close()
    assert "wrk_cli" in workers
