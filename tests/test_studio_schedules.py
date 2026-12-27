"""Phase 8 (MB8-04): scheduled newsroom runs through the durable jobs queue.

The schedule rows live on the existing ``jobs`` table (kind ``newsroom.schedule``) and are
drained by ``run_due_schedules`` using ``JobStore.due``, the same mechanism the publishing
queue and render worker use. Every scheduled run is a real newsroom run that stops at the
owner's approval stage: these tests prove it never approves and never publishes silently.
"""

from __future__ import annotations

import pytest

from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import audit, newsroom, publishing, schedules, secrets

TOPIC_INPUT = {
    "title": "Supreme Court hearing on environmental penalties",
    "url": "https://example.test/news/environmental-penalties-hearing",
    "publisher": "Example Law Reporter",
    "summary": (
        "The Supreme Court heard argument on how environmental penalties are calculated under"
        " the statute. The written order is expected within two weeks."
    ),
    "pillar_slug": "law-public-policy",
    "published_at": "2026-12-15",
}

# 2026-12-17T00:15Z is 05:45 IST; a 06:00 IST schedule is due at 00:30Z the same day.
NOW_BEFORE_MORNING = "2026-12-17T00:15:00+00:00"
DUE_MORNING = "2026-12-17T00:31:00+00:00"
NEXT_MORNING = "2026-12-18T00:30:00+00:00"
DUE_NEXT_MORNING = "2026-12-18T00:31:00+00:00"
NEXT_AFTER_THAT = "2026-12-19T00:30:00+00:00"


@pytest.fixture(autouse=True)
def _fresh_adapters():
    publishing.reset_adapters()
    try:
        yield
    finally:
        publishing.reset_adapters()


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


@pytest.fixture()
def db(env):
    connection = connect(env.database_file)
    try:
        yield connection
    finally:
        connection.close()


def _mock_channel(db, settings) -> dict:
    secrets.set_secret(db, settings, "mock_token", "mock-secret-value-123456")
    account = publishing.register_account(
        db,
        platform="mock",
        account_name="Mock channel",
        external_account_id="mock-ext-1",
        secret_ref="mock_token",
        scopes=["mock.publish"],
        actor="owner",
    )
    publishing.set_automatic(
        db, "mock", enabled=True, actor="owner", confirm=True, reason="schedule E2E channel"
    )
    return account


def _count(db, table: str) -> int:
    return int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _schedule_actions(db) -> list[str]:
    return [
        str(row[0])
        for row in db.execute(
            "SELECT action FROM audit_logs WHERE entity_type = 'schedule' ORDER BY seq"
        ).fetchall()
    ]


def test_create_lists_and_computes_next_occurrence_in_owner_timezone(db):
    first = schedules.create_schedule(
        db,
        task="discovery",
        at_local="6:00",
        tz="Asia/Kolkata",
        name="Morning discovery",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    assert first["created"] is True
    schedule = first["schedule"]
    assert schedule["schedule_id"].startswith("sch_")
    assert schedule["task"] == "discovery"
    assert schedule["name"] == "Morning discovery"
    assert schedule["every"] == "daily"
    assert schedule["at_local"] == "06:00"
    assert schedule["tz"] == "Asia/Kolkata"
    assert schedule["enabled"] is True
    assert schedule["status"] == "queued"
    # 06:00 IST is 00:30 UTC; now is 05:45 IST so the same day's occurrence is still ahead.
    assert schedule["next_run_at"] == DUE_MORNING.replace("00:31", "00:30")
    assert schedule["occurrences"] == 0
    assert schedule["input"] == TOPIC_INPUT
    assert "never publishes" in first["note"]

    job = JobStore(db).get(schedule["schedule_id"])
    assert job is not None
    assert job["kind"] == schedules.SCHEDULE_JOB_KIND
    assert job["run_after"] == "2026-12-17T00:30:00+00:00"
    assert job["status"] == "queued"

    duplicate = schedules.create_schedule(
        db,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        name="Morning discovery",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    assert duplicate["created"] is False
    assert duplicate["schedule"]["schedule_id"] == schedule["schedule_id"]
    assert _count(db, "jobs") == 1

    # A 09:30 IST schedule created at 10:30 IST rolls to the next day (09:30 IST = 04:00 UTC).
    later = schedules.create_schedule(
        db,
        task="research",
        at_local="09:30",
        tz="Asia/Kolkata",
        name="Mid-morning research",
        now="2026-12-17T05:00:00+00:00",
    )
    assert later["created"] is True
    assert later["schedule"]["next_run_at"] == "2026-12-18T04:00:00+00:00"
    assert later["schedule"]["input"] == {}

    production = schedules.create_schedule(
        db,
        task="production",
        at_local="18:00",
        tz="UTC",
        name="Evening production",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    assert production["created"] is True
    assert production["schedule"]["next_run_at"] == "2026-12-17T18:00:00+00:00"

    listed = schedules.list_schedules(db)
    assert {item["task"] for item in listed} == {"discovery", "research", "production"}
    assert len(listed) == 3
    assert schedules.get_schedule(db, schedule["schedule_id"])["task"] == "discovery"
    assert schedules.get_schedule(db, "sch_missing") is None
    assert "schedule.created" in _schedule_actions(db)
    assert audit.verify_chain(db)["ok"] is True


def test_validation_and_owner_scope(db):
    bad_cases = [
        {"task": "publishing", "at_local": "06:00", "tz": "Asia/Kolkata"},
        {"task": "discovery", "at_local": "25:00", "tz": "Asia/Kolkata"},
        {"task": "discovery", "at_local": "6", "tz": "Asia/Kolkata"},
        {"task": "discovery", "at_local": "06:00", "tz": ""},
        {"task": "discovery", "at_local": "06:00", "tz": "Europe/London"},
        {"task": "discovery", "at_local": "06:00", "tz": "Asia/Kolkata", "every": "weekly"},
    ]
    for kwargs in bad_cases:
        with pytest.raises(schedules.ScheduleError) as caught:
            schedules.create_schedule(db, now=NOW_BEFORE_MORNING, **kwargs)
        assert caught.value.code == "validation", kwargs
    assert _count(db, "jobs") == 0

    created = schedules.create_schedule(
        db,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    schedule_id = created["schedule"]["schedule_id"]
    for other in ("system", "writer", "editor", "analyst", "", "Owner"):
        with pytest.raises(schedules.ScheduleError) as caught:
            schedules.create_schedule(
                db, task="research", at_local="07:00", tz="UTC", actor=other
            )
        assert caught.value.code == "forbidden_actor"
        with pytest.raises(schedules.ScheduleError) as caught:
            schedules.list_schedules(db, actor=other)
        assert caught.value.code == "forbidden_actor"
        with pytest.raises(schedules.ScheduleError) as caught:
            schedules.get_schedule(db, schedule_id, actor=other)
        assert caught.value.code == "forbidden_actor"
        with pytest.raises(schedules.ScheduleError) as caught:
            schedules.set_enabled(db, schedule_id, enabled=False, actor=other)
        assert caught.value.code == "forbidden_actor"
    assert _count(db, "jobs") == 1
    assert schedules.get_schedule(db, schedule_id)["enabled"] is True

    with pytest.raises(schedules.ScheduleError) as caught:
        schedules.set_enabled(db, "sch_missing", enabled=False)
    assert caught.value.code == "not_found"


def test_due_tick_runs_newsroom_to_owner_approval_and_rearms(env, db):
    _mock_channel(db, env)
    adapter = publishing.MockAdapter(outcome="accepted")
    created = schedules.create_schedule(
        db,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        name="Morning discovery",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    schedule_id = created["schedule"]["schedule_id"]

    early = schedules.run_due_schedules(db, settings=env, adapter=adapter, now="2026-12-17T00:20:00+00:00")
    assert early["processed"] == 0
    assert _count(db, "workflow_runs") == 0

    tick = schedules.run_due_schedules(db, settings=env, adapter=adapter, now=DUE_MORNING)
    assert tick["processed"] == 1
    assert "never publishes" in tick["note"]
    result = tick["results"][0]
    assert result["schedule_id"] == schedule_id
    assert result["outcome"] == "awaiting_approval"
    assert result["next_run_at"] == NEXT_MORNING
    occurrence = result["occurrence"]
    assert occurrence["task"] == "discovery"
    assert occurrence["created"] is True
    assert occurrence["waiting"] is True
    assert occurrence["run_status"] == "awaiting_approval"
    assert occurrence["run_id"].startswith("wfr_")
    assert "approval" in occurrence["executed"]
    assert "publish" not in occurrence["executed"]

    run = newsroom.get_run(db, occurrence["run_id"])
    assert run["trigger"] == "schedule:discovery"
    assert run["actor"] == "owner"
    assert run["status"] == "awaiting_approval"
    stages = {stage["stage"]: stage for stage in run["stages"]}
    assert stages["approval"]["status"] == "waiting"
    for key in ("schedule", "publish", "analytics"):
        assert stages[key]["status"] == "pending"
    context = (run.get("detail") or {}).get("context") or {}
    assert context["campaign_id"]

    # Nothing was approved or published, even though a channel opted into automatic publishing.
    assert _count(db, "campaign_approvals") == 0
    assert _count(db, "publications") == 0
    assert len(adapter.sent) == 0
    assert len(adapter.checks) == 0

    schedule = schedules.get_schedule(db, schedule_id)
    assert schedule["enabled"] is True
    assert schedule["status"] == "queued"
    assert schedule["next_run_at"] == NEXT_MORNING
    assert schedule["occurrences"] == 1
    assert schedule["last_occurrence"]["run_id"] == occurrence["run_id"]
    assert schedule["last_occurrence"]["outcome"] == "awaiting_approval"
    job = JobStore(db).get(schedule_id)
    assert job["status"] == "queued"
    assert job["run_after"] == NEXT_MORNING
    assert job["result"]["next_run_at"] == NEXT_MORNING
    assert job["attempts"] == 1

    # Still the same day: nothing else is due.
    same_day = schedules.run_due_schedules(
        db, settings=env, adapter=adapter, now="2026-12-17T10:00:00+00:00"
    )
    assert same_day["processed"] == 0
    actions = _schedule_actions(db)
    assert actions[0] == "schedule.created"
    assert "schedule.ran" in actions
    assert audit.verify_chain(db)["ok"] is True


def test_second_due_while_run_awaits_approval_is_skipped_and_rearmed(env, db):
    adapter = publishing.MockAdapter(outcome="accepted")
    created = schedules.create_schedule(
        db,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    schedule_id = created["schedule"]["schedule_id"]
    first = schedules.run_due_schedules(db, settings=env, adapter=adapter, now=DUE_MORNING)
    first_run_id = first["results"][0]["occurrence"]["run_id"]
    assert _count(db, "workflow_runs") == 1

    second = schedules.run_due_schedules(db, settings=env, adapter=adapter, now=DUE_NEXT_MORNING)
    assert second["processed"] == 1
    result = second["results"][0]
    assert result["outcome"] == "skipped"
    assert result["next_run_at"] == NEXT_AFTER_THAT
    occurrence = result["occurrence"]
    assert occurrence["created"] is False
    assert occurrence["run_id"] == first_run_id
    assert occurrence["waiting"] is True
    assert "awaiting_approval" in occurrence["message"]
    assert _count(db, "workflow_runs") == 1
    run = newsroom.get_run(db, first_run_id)
    assert run["status"] == "awaiting_approval"
    stages = {stage["stage"]: stage for stage in run["stages"]}
    assert stages["approval"]["attempts"] == 1
    assert _count(db, "publications") == 0
    assert len(adapter.sent) == 0

    schedule = schedules.get_schedule(db, schedule_id)
    assert schedule["next_run_at"] == NEXT_AFTER_THAT
    assert schedule["occurrences"] == 2
    assert schedule["last_occurrence"]["outcome"] == "skipped"
    assert _schedule_actions(db)[-1] == "schedule.skipped"


def test_disabled_schedule_does_not_run_and_enable_rearms(env, db):
    adapter = publishing.MockAdapter(outcome="accepted")
    created = schedules.create_schedule(
        db,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    schedule_id = created["schedule"]["schedule_id"]

    off = schedules.set_enabled(
        db, schedule_id, enabled=False, now="2026-12-17T00:10:00+00:00"
    )
    assert off["enabled"] is False
    assert off["status"] == "cancelled"
    assert off["next_run_at"] == ""
    due_off = schedules.run_due_schedules(db, settings=env, adapter=adapter, now=DUE_MORNING)
    assert due_off["processed"] == 0
    assert _count(db, "workflow_runs") == 0

    on = schedules.set_enabled(
        db, schedule_id, enabled=True, now="2026-12-17T00:20:00+00:00"
    )
    assert on["enabled"] is True
    assert on["status"] == "queued"
    assert on["next_run_at"] == "2026-12-17T00:30:00+00:00"
    again = schedules.set_enabled(
        db, schedule_id, enabled=True, now="2026-12-17T00:25:00+00:00"
    )
    assert again["next_run_at"] == on["next_run_at"]
    assert _schedule_actions(db).count("schedule.enabled") == 1

    due_on = schedules.run_due_schedules(db, settings=env, adapter=adapter, now=DUE_MORNING)
    assert due_on["processed"] == 1
    assert due_on["results"][0]["outcome"] == "awaiting_approval"
    assert _count(db, "workflow_runs") == 1
    assert _schedule_actions(db)[0] == "schedule.created"
    assert "schedule.disabled" in _schedule_actions(db)
    assert "schedule.enabled" in _schedule_actions(db)


def test_production_task_runs_with_its_trigger_and_no_input_blocks_honestly(env, db):
    adapter = publishing.MockAdapter(outcome="accepted")
    created = schedules.create_schedule(
        db,
        task="production",
        at_local="18:00",
        tz="UTC",
        name="Evening production",
        input=TOPIC_INPUT,
        now=NOW_BEFORE_MORNING,
    )
    schedule_id = created["schedule"]["schedule_id"]
    tick = schedules.run_due_schedules(db, settings=env, adapter=adapter, now="2026-12-17T18:05:00+00:00")
    assert tick["processed"] == 1
    result = tick["results"][0]
    assert result["outcome"] == "awaiting_approval"
    run = newsroom.get_run(db, result["occurrence"]["run_id"])
    assert run["trigger"] == "schedule:production"
    assert result["next_run_at"] == "2026-12-18T18:00:00+00:00"
    assert schedules.get_schedule(db, schedule_id)["task"] == "production"

    # A research schedule with no input and no discovered topics: the run is created, stops at
    # its first stage as blocked ('no_topic'), is recorded honestly and the schedule re-arms.
    # (It shares the queue with the production schedule, which is active, so use a fresh DB.)
    fresh = connect(env.database_file.parent / "fresh_schedules.db")
    try:
        schedules.create_schedule(
            fresh,
            task="research",
            at_local="06:00",
            tz="UTC",
            now=NOW_BEFORE_MORNING,
        )
        blocked = schedules.run_due_schedules(
            fresh, settings=env, adapter=adapter, now="2026-12-17T06:05:00+00:00"
        )
        assert blocked["processed"] == 1
        outcome = blocked["results"][0]
        assert outcome["outcome"] == "blocked"
        assert outcome["occurrence"]["run_status"] == "blocked"
        assert outcome["next_run_at"] == "2026-12-18T06:00:00+00:00"
        assert _count(fresh, "publications") == 0
        assert len(adapter.sent) == 0
    finally:
        fresh.close()


def test_a_malformed_schedule_row_fails_once_and_is_not_rearmed(db):
    JobStore(db).create(
        schedules.SCHEDULE_JOB_KIND,
        "Broken schedule",
        job_id="sch_broken",
        payload={"task": "bogus", "at_local": "06:00", "tz": "UTC", "enabled": True, "history": []},
        run_after="2026-12-17T00:00:00+00:00",
        now="2026-12-16T00:00:00+00:00",
    )
    db.commit()
    tick = schedules.run_due_schedules(db, now=DUE_MORNING)
    assert tick["processed"] == 1
    result = tick["results"][0]
    assert result["outcome"] == "error"
    assert result["next_run_at"] == ""
    assert "unknown schedule task" in result["occurrence"]["message"]
    job = JobStore(db).get("sch_broken")
    assert job["status"] == "error"
    assert "unknown schedule task" in str(job["error"])
    assert _count(db, "workflow_runs") == 0

    again = schedules.run_due_schedules(db, now="2026-12-18T00:00:00+00:00")
    assert again["processed"] == 0
    assert _schedule_actions(db) == ["schedule.error"]
    assert schedules.get_schedule(db, "sch_broken")["enabled"] is False
