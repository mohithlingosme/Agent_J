"""Select the next piece of desktop-migration work, from the command line.

    scripts\\work.cmd status
    scripts\\work.cmd list
    scripts\\work.cmd next
    scripts\\work.cmd tick                 (what the hourly task runs)
    scripts\\work.cmd claim P02-01
    scripts\\work.cmd done P01-01 --note "evidence, measured today"
    scripts\\work.cmd release P02-01 --why "needs the desktop venv first"

The backlog is `docs\\DESKTOP_MIGRATION_BACKLOG.md`; the claim is one
`migration.claim` row in the durable `jobs` table; the log is
`docs\\DESKTOP_MIGRATION_LOG.md`. `tick` selects at most one task, refuses while
a claim is open, and never loads a model or touches the network.

Exit codes: 0 for every normal outcome including BUSY and IDLE (the scheduled
task must not look failed when there is simply nothing to do), 1 for a refusal
or an unreadable backlog, 2 for a usage error from argparse.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.config import Settings  # noqa: E402
from lexbrief.jobs import JobStore  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402
from lexbrief.workqueue import (  # noqa: E402
    CLAIM_KIND,
    BacklogError,
    WorkQueue,
    default_paths,
    status_line,
)


def _queue(args: argparse.Namespace) -> tuple[WorkQueue, Any]:
    paths = default_paths(PROJECT_ROOT)
    backlog = Path(args.backlog) if args.backlog else paths["backlog"]
    todo = Path(args.todo) if args.todo else paths["todo"]
    log = Path(args.log) if args.log else paths["log"]
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    store = JobStore(connection)
    args.settings = settings
    return WorkQueue(backlog, store, todo=todo, log=log), connection


def _reconcile(queue: WorkQueue) -> list[str]:
    """Cancel queue rows the backlog no longer claims; return their task ids."""
    open_task = queue.claimed()
    keep = open_task.task_id if open_task is not None else ""
    cancelled: list[str] = []
    for job in queue.store.list(kind=CLAIM_KIND, status="queued", limit=50):
        payload = job.get("payload") or {}
        task_id = str(payload.get("task_id") or "")
        if task_id and task_id != keep:
            queue.store.finish(
                str(job["job_id"]),
                "cancelled",
                error=f"the backlog no longer claims {task_id}",
                message=f"reconciled at the next tick; {task_id} is not claimed",
            )
            cancelled.append(task_id)
    return cancelled


def cmd_status(args: argparse.Namespace, queue: WorkQueue) -> int:
    from lexbrief import resources

    counts = queue.counts()
    totals = queue.totals()
    lean = resources.lean_state(args.settings)
    if lean["enabled"]:
        since = lean["since"] or "an earlier session"
        why = lean["reason"] or "no reason recorded"
        print(f"lean mode: ON since {since} — {why}; the hourly tick pauses")
    print(status_line(queue))
    for phase, bucket in counts.items():
        print(
            f"  {phase:<44} {bucket['done']:>2}/{bucket['total']:<2} done"
            + (f", {bucket['claim']} claimed" if bucket["claim"] else "")
        )
    open_task = queue.claimed()
    if open_task is not None:
        job = queue.claim_job(open_task.task_id)
        state = (job or {}).get("status", "no queue row")
        print(
            f"claim: {open_task.task_id} since {open_task.claimed or '?'} "
            f"— job mig_{open_task.task_id}: {state}"
        )
    print(f"totals: {totals['done']}/{totals['total']} done, {totals['claim']} claimed")
    return 0


def cmd_list(args: argparse.Namespace, queue: WorkQueue) -> int:
    marks = {"todo": " ", "claim": "~", "done": "x"}
    for task in queue.tasks:
        if not args.all and task.status == "done":
            continue
        if args.phase and args.phase.lower() not in task.phase.lower():
            continue
        print(
            f"- [{marks[task.status]}] {task.task_id} ({task.size or '?'}) "
            f"{task.title}"
        )
    return 0


def cmd_next(args: argparse.Namespace, queue: WorkQueue) -> int:
    open_task = queue.claimed()
    if open_task is not None:
        if args.json:
            print(json.dumps(open_task.as_dict(), ensure_ascii=False, indent=2))
        else:
            print(
                f"claimed: {open_task.task_id} — {open_task.title} "
                f"(since {open_task.claimed or '?'})"
            )
        return 0
    task, blocked = queue.select()
    if task is None:
        print("nothing selectable: every pending task waits on an unfinished dependency")
        for item in blocked:
            print(f"  blocked {item.task_id}: needs {', '.join(item.depends)}")
        return 0
    if args.json:
        print(json.dumps(task.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"next: {task.task_id} — {task.title}")
        print(f"  phase: {task.phase}")
        print(f"  size: {task.size or '?'}")
        print(f"  done when: {task.done_when}")
        if blocked:
            print(f"  chosen ahead of {len(blocked)} blocked task(s)")
    return 0


def cmd_tick(args: argparse.Namespace, queue: WorkQueue) -> int:
    from lexbrief import resources

    lean = resources.lean_state(args.settings)
    if lean["enabled"]:
        since = lean["since"] or "an earlier session"
        why = lean["reason"] or "no reason recorded"
        print(f"LEAN paused — selector off since {since} ({why}); nothing claimed")
        return 0
    queue.refresh()
    released = _reconcile(queue)
    for task_id in released:
        print(f"reconciled: cancelled the stale claim row for {task_id}")
    open_task = queue.claimed()
    if open_task is not None:
        queue.ensure_claim_job(open_task)
        print(
            f"BUSY {open_task.task_id} claimed {open_task.claimed or '?'} — "
            f"finish (`work done {open_task.task_id} --note ...`) or release it first"
        )
        return 0
    task, blocked = queue.select()
    if task is None:
        totals = queue.totals()
        print(
            f"IDLE no selectable task — {totals['done']}/{totals['total']} done, "
            f"{len(blocked)} blocked"
        )
        return 0
    if args.dry_run:
        print(f"WOULD SELECT {task.task_id} — {task.title}")
        return 0
    claimed = queue.claim(task.task_id, actor=args.actor)
    print(f"SELECTED {claimed.task_id} — {claimed.title}")
    print(f"  phase: {claimed.phase}; size: {claimed.size or '?'}")
    print(f"  done when: {claimed.done_when}")
    print(f"  queue row: mig_{claimed.task_id} (kind {CLAIM_KIND})")
    return 0


def cmd_claim(args: argparse.Namespace, queue: WorkQueue) -> int:
    task = queue.claim(args.task_id, actor=args.actor)
    print(f"claimed {task.task_id} — {task.title}")
    print(f"queue row: mig_{task.task_id}")
    return 0


def cmd_done(args: argparse.Namespace, queue: WorkQueue) -> int:
    task = queue.finish(args.task_id, args.note, by=args.by)
    print(f"done {task.task_id} — {task.title}")
    print(f"  recorded: {task.finished}")
    return 0


def cmd_release(args: argparse.Namespace, queue: WorkQueue) -> int:
    task = queue.release(args.task_id, why=args.why)
    print(f"released {task.task_id} — {task.title}")
    return 0


def cmd_sync(args: argparse.Namespace, queue: WorkQueue) -> int:
    changed = queue.sync_todo()
    if not changed:
        print("no migration block in TODO.md; nothing written")
        return 0
    for line in queue.todo_lines():
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="work",
        description="Select desktop-migration work from the backlog, one claim at a time.",
    )
    parser.add_argument("--backlog", default="", help="backlog file (default docs\\DESKTOP_MIGRATION_BACKLOG.md)")
    parser.add_argument("--todo", default="", help="TODO.md to keep in step (default: the project's)")
    parser.add_argument("--log", default="", help="append-only log (default docs\\DESKTOP_MIGRATION_LOG.md)")
    sub = parser.add_subparsers(dest="verb", required=True)

    status = sub.add_parser("status", help="counts, the open claim and what is next")
    status.set_defaults(func=cmd_status)

    listing = sub.add_parser("list", help="one line per task")
    listing.add_argument("--all", action="store_true", help="include finished tasks")
    listing.add_argument("--phase", default="", help="filter by phase substring")
    listing.set_defaults(func=cmd_list)

    upcoming = sub.add_parser("next", help="the task a tick would select")
    upcoming.add_argument("--json", action="store_true")
    upcoming.set_defaults(func=cmd_next)

    tick = sub.add_parser("tick", help="what the hourly task runs: reconcile, then select one")
    tick.add_argument("--dry-run", action="store_true", help="print the choice without claiming")
    tick.add_argument("--actor", default="work-selector", help="name recorded on the claim")
    tick.set_defaults(func=cmd_tick)

    claim = sub.add_parser("claim", help="claim a named task")
    claim.add_argument("task_id")
    claim.add_argument("--actor", default="work-selector")
    claim.set_defaults(func=cmd_claim)

    done = sub.add_parser("done", help="finish a claimed task with its evidence")
    done.add_argument("task_id")
    done.add_argument("--note", required=True, help="what was measured or changed — the evidence")
    done.add_argument("--by", default="", help="who finished it (default: this Windows user)")
    done.set_defaults(func=cmd_done)

    release = sub.add_parser("release", help="give a claim back without finishing it")
    release.add_argument("task_id")
    release.add_argument("--why", default="", help="why the claim is being returned")
    release.set_defaults(func=cmd_release)

    sync = sub.add_parser("sync", help="rewrite the TODO.md migration block from the backlog")
    sync.set_defaults(func=cmd_sync)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    queue, connection = _queue(args)
    try:
        return int(args.func(args, queue))
    except BacklogError as exc:
        print(f"work: {exc}", file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
