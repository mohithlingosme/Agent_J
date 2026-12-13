"""Durable jobs: the queue survives a restart and cannot wedge itself."""

from __future__ import annotations

import time

import pytest

from lexbrief.admin.jobs import Job, JobBusy, JobManager
from lexbrief.jobs import JobStore, enqueue, new_job_id
from lexbrief.storage.repo import connect

NOW = "2026-11-05T08:00:00+00:00"
OLDER = "2026-11-05T07:00:00+00:00"
LATER = "2026-11-05T08:30:00+00:00"


@pytest.fixture()
def store():
    # shared=True matches the panel: the worker thread writes job rows while the
    # request thread reads them.
    connection = connect(":memory:", shared=True)
    yield JobStore(connection)
    connection.close()


def _iso(offset_seconds: float) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat(
        timespec="seconds"
    )


# -- store ----------------------------------------------------------------


def test_create_defaults_to_queued(store: JobStore) -> None:
    job = store.create("image-pack", "Build Instagram pack", payload={"brief_id": "brf_1"})
    assert job["status"] == "queued"
    assert job["payload"] == {"brief_id": "brf_1"}
    assert job["attempts"] == 0
    assert store.counts() == {"queued": 1}


def test_recreating_the_same_id_requeues_rather_than_duplicating(store: JobStore) -> None:
    store.create("render", "first", job_id="job_fixed")
    store.create("render", "second", job_id="job_fixed")
    rows = store.list()
    assert len(rows) == 1
    assert rows[0]["title"] == "second"
    assert rows[0]["status"] == "queued"


def test_progress_and_finish_are_persisted(store: JobStore) -> None:
    job = store.create("brief", "Draft", job_id="job_p")
    store.progress("job_p", "extracting context")
    store.start("job_p", worker="panel")
    running = store.get("job_p")
    assert running["status"] == "running" and running["attempts"] == 1
    assert running["message"] == "extracting context"
    store.finish("job_p", "ok", result={"pack_id": "brf_1/2026"})
    done = store.get("job_p")
    assert done["status"] == "ok" and done["result"] == {"pack_id": "brf_1/2026"}
    assert done["finished_at"]


def test_unknown_status_is_rejected(store: JobStore) -> None:
    store.create("brief", "Draft", job_id="job_x")
    with pytest.raises(ValueError):
        store.finish("job_x", "magically_done")


def test_defer_keeps_the_job_and_sets_a_retry_time(store: JobStore) -> None:
    store.create("brief", "Draft", job_id="job_d")
    store.defer("job_d", reason="free RAM below the floor", retry_in_minutes=30)
    row = store.get("job_d")
    assert row["status"] == "deferred"
    assert row["run_after"] > _iso(0)
    assert row["finished_at"] == ""


def test_due_respects_run_after_and_priority(store: JobStore) -> None:
    store.create("brief", "later", job_id="j1", priority=50, run_after=_iso(3600))
    store.create("brief", "now-low", job_id="j2", priority=5)
    store.create("brief", "now-high", job_id="j3", priority=500)
    store.conn.execute("UPDATE jobs SET run_after = '' WHERE job_id IN ('j2','j3')")
    due = [row["job_id"] for row in store.due(kind="brief")]
    assert due == ["j2", "j3"], "past-due first, then priority"
    assert [row["job_id"] for row in store.due()] == ["j2", "j3"]


def test_claimed_active_job_is_visible(store: JobStore) -> None:
    store.create("image-pack", "Pack", job_id="j_run")
    store.start("j_run", worker="panel")
    assert store.active()["job_id"] == "j_run"
    store.finish("j_run", "ok")
    assert store.active() is None


def test_interrupted_jobs_are_abandoned_only_when_old(store: JobStore) -> None:
    store.create("brief", "fresh", job_id="j_fresh")
    store.start("j_fresh", worker="dead-panel")
    assert store.abandon_interrupted(grace_seconds=3600) == []
    assert store.get("j_fresh")["status"] == "running"
    store.conn.execute("UPDATE jobs SET started_at = ? WHERE job_id='j_fresh'", (OLDER,))
    assert store.abandon_interrupted(grace_seconds=3600, now=LATER) == ["j_fresh"]
    row = store.get("j_fresh")
    assert row["status"] == "abandoned"
    assert "worker disappeared" in row["error"]
    assert store.active() is None


def test_running_job_is_never_pruned(store: JobStore) -> None:
    for index in range(12):
        store.create("brief", f"job {index}", job_id=f"j{index}")
        store.finish(f"j{index}", "ok")
    store.create("brief", "alive", job_id="j_alive")
    store.start("j_alive")
    removed = store.prune(keep=10)
    assert removed == 2
    assert store.get("j_alive")["status"] == "running"
    assert len(store.list()) == 11


def test_malformed_json_columns_do_not_crash_reads(store: JobStore) -> None:
    store.create("brief", "Draft", job_id="j_bad")
    store.conn.execute("UPDATE jobs SET result_json = 'not json' WHERE job_id='j_bad'")
    row = store.get("j_bad")
    assert row["result"] == {"raw": "not json"}


def test_enqueue_batches(store: JobStore) -> None:
    created = enqueue(
        store,
        "seo",
        "Score",
        jobs=[{"title": "one", "item_id": "itm_1"}, {"title": "two", "item_id": "itm_2"}],
    )
    assert [job["title"] for job in created] == ["one", "two"]
    assert created[0]["payload"]["item_id"] == "itm_1"
    assert new_job_id("job").startswith("job_")


# -- manager wiring -------------------------------------------------------


def test_manager_mirrors_a_finished_job(store: JobStore) -> None:
    manager = JobManager(store)
    job = manager.submit("brief", "Draft a brief", lambda j: {"words": 420})
    for _ in range(200):
        if not manager.get(job.id).running:
            break
        time.sleep(0.01)
    row = store.get(job.id)
    assert row["status"] == "ok"
    assert row["result"] == {"words": 420}
    assert row["kind"] == "brief"


def test_manager_mirrors_progress_lines(store: JobStore) -> None:
    manager = JobManager(store)

    def work(job: Job) -> str:
        job.progress("loading model")
        return "done"

    job = manager.submit("brief", "Draft", work)
    for _ in range(200):
        if store.get(job.id)["status"] == "ok":
            break
        time.sleep(0.01)
    assert store.get(job.id)["message"] == "loading model"


def test_manager_mirrors_failure_with_traceback(store: JobStore) -> None:
    manager = JobManager(store)

    def work(job: Job) -> None:
        raise RuntimeError("Ollama is not reachable")

    job = manager.submit("brief", "Draft", work)
    for _ in range(200):
        if store.get(job.id)["status"] == "error":
            break
        time.sleep(0.01)
    row = store.get(job.id)
    assert row["status"] == "error"
    assert "Ollama is not reachable" in row["error"]
    assert "Traceback" in str(row["result"])


def test_restart_recovers_a_job_from_the_previous_process(store: JobStore) -> None:
    first = JobManager(store)
    job = first.submit("image-pack", "Build pack", lambda j: {"pack_id": "brf_1/stamp"})
    for _ in range(200):
        if store.get(job.id)["status"] == "ok":
            break
        time.sleep(0.01)
    second = JobManager(store)
    assert second.get(job.id) is not None, "the id must survive the restart"
    assert second.get(job.id).status == "ok"
    assert second.get(job.id).result == {"pack_id": "brf_1/stamp"}
    assert second.get(job.id).restored is True
    assert [j.id for j in second.history()] == [job.id]


def test_startup_abandons_an_orphan_running_row(store: JobStore) -> None:
    store.create("image-pack", "Left running", job_id="j_orphan")
    store.start("j_orphan", worker="dead")
    store.conn.execute("UPDATE jobs SET started_at = ? WHERE job_id='j_orphan'", (NOW,))
    JobManager(store)
    assert store.get("j_orphan")["status"] == "abandoned"


def test_busy_guard_still_works_without_a_store() -> None:
    manager = JobManager(None)
    manager.submit("brief", "Slow", lambda j: time.sleep(0.4))
    with pytest.raises(JobBusy):
        manager.submit("brief", "Second", lambda j: "never")
    assert manager.active().status == "running"
    time.sleep(0.5)
    assert manager.active() is None


def test_a_broken_store_does_not_break_the_panel(store: JobStore) -> None:
    manager = JobManager(store)
    store.conn.close()  # history writes now raise
    job = manager.submit("brief", "Draft", lambda j: "ok")
    for _ in range(200):
        if not manager._jobs[job.id].running:
            break
        time.sleep(0.01)
    assert manager.get(job.id).status == "ok"
