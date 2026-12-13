"""The desktop-migration work selector: one claim, evidence, and no inventions.

The selector's whole value is that it cannot get ahead of the work: a second
tick is BUSY, a finish needs a note, and the file — not the queue — is what the
next tick believes.
"""

from __future__ import annotations

import json

import pytest

from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.workqueue import (
    CLAIM_KIND,
    BacklogError,
    WorkQueue,
    parse_backlog,
)

BACKLOG = """# test backlog

## Phase 01 — One
- [ ] P01-01 — First task
  - size: S
  - depends: —
  - done when: first is measured.
- [ ] P01-02 — Second task
  - size: M
  - depends: P01-01
  - done when: second follows first.

## Phase 02 — Two
- [ ] P02-01 — Third task
  - size: L
  - depends: P01-02, P01-01
  - done when: third waits for two.
- [ ] P02-02 — Fourth task
  - size: S
  - depends: —
  - done when: fourth is independent.
"""


@pytest.fixture()
def store():
    connection = connect(":memory:", shared=True)
    yield JobStore(connection)
    connection.close()


def _queue(tmp_path, store: JobStore, todo: str | None = None) -> WorkQueue:
    backlog = tmp_path / "BACKLOG.md"
    backlog.write_text(BACKLOG, encoding="utf-8")
    todo_path = None
    if todo is not None:
        todo_path = tmp_path / "TODO.md"
        # newline="" keeps the fixture's CRLF intact; the default write mode
        # would turn every "\r\n" into "\r\r\n" on Windows.
        todo_path.write_text(todo, encoding="utf-8", newline="")
    return WorkQueue(backlog, store, todo=todo_path, log=tmp_path / "LOG.md")


def test_parse_counts_and_fields(tmp_path, store):
    queue = _queue(tmp_path, store)
    tasks = queue.refresh()
    assert [task.task_id for task in tasks] == ["P01-01", "P01-02", "P02-01", "P02-02"]
    assert tasks[2].depends == ["P01-02", "P01-01"]
    assert tasks[0].phase == "Phase 01 — One"
    assert queue.totals() == {"todo": 4, "claim": 0, "done": 0, "total": 4}


def test_select_prefers_file_order_and_reports_blocked(tmp_path, store):
    queue = _queue(tmp_path, store)
    task, blocked = queue.select()
    assert task.task_id == "P01-01"
    assert [item.task_id for item in blocked] == ["P01-02", "P02-01"]


def test_a_claimed_task_hands_the_slot_to_independent_work(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", now="2026-12-13T10:00:00+00:00")
    task, blocked = queue.select()
    # P01-02 waits on P01-01; P02-02 has no dependency, so it may jump ahead.
    assert task.task_id == "P02-02"
    assert {item.task_id for item in blocked} == {"P01-02", "P02-01"}


def test_claim_writes_marker_queue_row_and_job_payload(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", actor="tester", now="2026-12-13T10:00:00+00:00")
    text = (tmp_path / "BACKLOG.md").read_text(encoding="utf-8")
    assert "- [~] P01-01 — First task" in text
    assert "  - claimed: 2026-12-13T10:00:00+00:00 by tester" in text
    job = store.get("mig_P01-01")
    assert job["kind"] == CLAIM_KIND and job["status"] == "queued"
    assert job["payload"]["task_id"] == "P01-01"
    log = (tmp_path / "LOG.md").read_text(encoding="utf-8")
    assert "CLAIM P01-01 by tester (job mig_P01-01)" in log


def test_a_second_claim_is_refused_while_one_is_open(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", now="2026-12-13T10:00:00+00:00")
    with pytest.raises(BacklogError, match="still claimed"):
        queue.claim("P02-02", now="2026-12-13T10:01:00+00:00")


def test_a_dependency_must_be_done_before_a_claim(tmp_path, store):
    queue = _queue(tmp_path, store)
    with pytest.raises(BacklogError, match="depends on unfinished P01-01"):
        queue.claim("P01-02", now="2026-12-13T10:00:00+00:00")


def test_finish_requires_evidence_and_then_closes_the_row(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", now="2026-12-13T10:00:00+00:00")
    with pytest.raises(BacklogError, match="evidence"):
        queue.finish("P01-01", "ok")
    queue.finish(
        "P01-01",
        "backup and archive hashed, values in the doc",
        by="mohit",
        now="2026-12-13T11:00:00+00:00",
    )
    text = (tmp_path / "BACKLOG.md").read_text(encoding="utf-8")
    assert "- [x] P01-01 — First task" in text
    assert "  - finished: 2026-12-13T11:00:00+00:00 by mohit" in text
    assert "  - claimed:" not in text
    job = store.get("mig_P01-01")
    assert job["status"] == "ok"
    assert job["result"]["by"] == "mohit"
    assert queue.select()[0].task_id == "P01-02"


def test_release_returns_the_task_and_cancels_the_row(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", now="2026-12-13T10:00:00+00:00")
    queue.release("P01-01", why="needs the desktop venv first", now="2026-12-13T10:30:00+00:00")
    text = (tmp_path / "BACKLOG.md").read_text(encoding="utf-8")
    assert "- [ ] P01-01 — First task" in text
    assert "  - claimed:" not in text
    assert store.get("mig_P01-01")["status"] == "cancelled"
    assert queue.select()[0].task_id == "P01-01"


def test_sync_rewrites_only_the_delimited_block_and_keeps_crlf(tmp_path, store):
    todo = (
        "# TODO\r\n\r\nbefore\r\n"
        "<!-- migration:begin -->\r\nold\r\n<!-- migration:end -->\r\n"
        "after\r\n"
    )
    queue = _queue(tmp_path, store, todo=todo)
    assert queue.sync_todo() is True
    raw = (tmp_path / "TODO.md").read_bytes()
    text = raw.decode("utf-8")
    assert "before" in text and "after" in text
    assert "old" not in text
    assert "Desktop migration: 0/4 done, 0 claimed" in text
    # The file arrived CRLF and must leave CRLF: no line may end in a bare LF.
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_sync_is_a_no_op_without_the_markers(tmp_path, store):
    queue = _queue(tmp_path, store, todo="# TODO\n\nno block here\n")
    assert queue.sync_todo() is False
    assert (tmp_path / "TODO.md").read_text(encoding="utf-8") == "# TODO\n\nno block here\n"


def test_a_malformed_checkbox_line_is_named(tmp_path, store):
    bad = "## Phase 01 — One\n- [ ] not a task id — title\n"
    with pytest.raises(BacklogError, match="line 2"):
        parse_backlog(bad)


def test_claim_job_is_restored_when_the_row_is_missing(tmp_path, store):
    queue = _queue(tmp_path, store)
    queue.claim("P01-01", now="2026-12-13T10:00:00+00:00")
    store.conn.execute("DELETE FROM jobs")
    store.conn.commit()
    task = queue.claimed()
    job = queue.ensure_claim_job(task)
    assert job["job_id"] == "mig_P01-01"
    assert json.loads(json.dumps(job["payload"]))["task_id"] == "P01-01"
