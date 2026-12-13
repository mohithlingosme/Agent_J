"""The desktop-migration work selector.

The owner asked for a local automation that, on an interval, selects the next
specific piece of work from the migration plan. This module is that selector.
It walks ``docs/DESKTOP_MIGRATION_BACKLOG.md`` — one checked line per task,
three machine-readable bullets under it — and claims exactly one task at a
time, recording the claim in the platform's own durable queue (``jobs``, kind
``migration.claim``) so the selection survives a restart and is visible to the
panel that will grow from it.

What it deliberately does not do: run the task. A migration task is a piece of
engineering, not a command, and an unattended shell timer is the wrong hand for
it. The claim is the contract — an agent session (or the owner) works the task,
then records the evidence with ``work done``. The next tick refuses to select
anything while a claim is open, which is the same one-at-a-time rule the model
gateway follows.

The file is the source of truth. A claim the backlog does not show is not a
claim, and a selector run that disagrees with the file repairs the file rather
than trusting the queue row.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief.jobs import JobStore
from lexbrief.sysinfo import utc_now

CLAIM_KIND = "migration.claim"
#: The three states a checkbox can hold: pending, claimed, done.
MARKERS = {" ": "todo", "~": "claim", "x": "done"}
MARKER_FOR = {value: key for key, value in MARKERS.items()}
TASK_RE = re.compile(r"^- \[(?P<mark>[ x~])\] (?P<id>[A-Z]\d{2}-\d{2}) — (?P<title>.+?)\s*$")
META_RE = re.compile(
    r"^  - (?P<key>size|depends|done when|claimed|finished|note): (?P<value>.*?)\s*$"
)
PHASE_RE = re.compile(r"^## (?P<name>.+?)\s*$")
META_KEYS = ("size", "depends", "done when", "claimed", "finished", "note")

#: A done note shorter than this is a shrug, not evidence.
MIN_NOTE = 12

TODO_BEGIN = "<!-- migration:begin -->"
TODO_END = "<!-- migration:end -->"


class BacklogError(RuntimeError):
    """The backlog file is missing, unreadable, or malformed."""


@dataclass
class Task:
    task_id: str
    title: str
    phase: str
    status: str
    size: str
    depends_text: str
    done_when: str
    claimed: str = ""
    finished: str = ""
    note: str = ""
    line: int = 0      # index of the marker line
    end: int = 0       # index one past the last metadata line

    @property
    def depends(self) -> list[str]:
        text = self.depends_text.strip()
        if not text or text in ("—", "-", "none", "None"):
            return []
        return [part.strip() for part in text.split(",") if part.strip()]

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "phase": self.phase,
            "status": self.status,
            "size": self.size,
            "depends": self.depends,
            "done_when": self.done_when,
            "claimed": self.claimed,
            "finished": self.finished,
            "note": self.note,
        }


def _eol(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return "\n"


def parse_backlog(text: str) -> list[Task]:
    """Parse the backlog into ordered tasks. Raises on a malformed checkbox line."""
    lines = text.splitlines(keepends=True)
    tasks: list[Task] = []
    phase = ""
    index = 0
    while index < len(lines):
        stripped = lines[index].rstrip("\r\n")
        header = PHASE_RE.match(stripped)
        if header:
            phase = header.group("name")
            index += 1
            continue
        task_match = TASK_RE.match(stripped)
        if not task_match:
            if stripped.startswith("- [") and " — " in stripped:
                raise BacklogError(
                    f"line {index + 1}: checkbox line does not follow the format: {stripped!r}"
                )
            index += 1
            continue
        task = Task(
            task_id=task_match.group("id"),
            title=task_match.group("title"),
            phase=phase,
            status=MARKERS[task_match.group("mark")],
            size="",
            depends_text="",
            done_when="",
            line=index,
        )
        cursor = index + 1
        while cursor < len(lines):
            meta = META_RE.match(lines[cursor].rstrip("\r\n"))
            if not meta:
                break
            key, value = meta.group("key"), meta.group("value")
            if key == "size":
                task.size = value
            elif key == "depends":
                task.depends_text = value
            elif key == "done when":
                task.done_when = value
            elif key == "claimed":
                task.claimed = value
            elif key == "finished":
                task.finished = value
            elif key == "note":
                task.note = value
            cursor += 1
        task.end = cursor
        tasks.append(task)
        index = cursor
    return tasks


class WorkQueue:
    """One backlog file, one durable queue, one claim at a time."""

    def __init__(
        self,
        backlog: Path,
        store: JobStore,
        *,
        todo: Path | None = None,
        log: Path | None = None,
    ) -> None:
        self.backlog = Path(backlog)
        self.store = store
        self.todo = Path(todo) if todo else None
        self.log = Path(log) if log else None
        self._text = ""
        self._tasks: list[Task] = []

    # -- reading ---------------------------------------------------------

    def refresh(self) -> list[Task]:
        try:
            with self.backlog.open("r", encoding="utf-8", newline="") as handle:
                self._text = handle.read()
        except OSError as exc:
            raise BacklogError(f"cannot read {self.backlog}: {exc}") from exc
        self._tasks = parse_backlog(self._text)
        if not self._tasks:
            raise BacklogError(f"{self.backlog} contains no task lines")
        return self._tasks

    @property
    def tasks(self) -> list[Task]:
        if not self._tasks:
            self.refresh()
        return self._tasks

    def by_id(self, task_id: str) -> Task | None:
        wanted = task_id.strip().upper()
        for task in self.tasks:
            if task.task_id == wanted:
                return task
        return None

    def counts(self) -> dict[str, dict[str, int]]:
        phases: dict[str, dict[str, int]] = {}
        for task in self.tasks:
            bucket = phases.setdefault(
                task.phase or "(none)", {"todo": 0, "claim": 0, "done": 0, "total": 0}
            )
            bucket[task.status] += 1
            bucket["total"] += 1
        return phases

    def totals(self) -> dict[str, int]:
        totals = {"todo": 0, "claim": 0, "done": 0, "total": 0}
        for bucket in self.counts().values():
            for key in totals:
                totals[key] += bucket[key]
        return totals

    def claimed(self) -> Task | None:
        for task in self.tasks:
            if task.status == "claim":
                return task
        return None

    def claim_job(self, task_id: str) -> dict[str, Any] | None:
        wanted = f"mig_{task_id}"
        return self.store.get(wanted)

    def select(self) -> tuple[Task | None, list[Task]]:
        """The first pending task whose dependencies are all done.

        Returns ``(task, blocked)`` where ``blocked`` lists the tasks examined
        and skipped because a dependency is not done — useful for explaining
        why the chosen task is the right one.
        """
        done = {task.task_id for task in self.tasks if task.status == "done"}
        blocked: list[Task] = []
        chosen: Task | None = None
        for task in self.tasks:
            if task.status != "todo":
                continue
            unmet = [dep for dep in task.depends if dep not in done]
            if unmet:
                blocked.append(task)
                continue
            if chosen is None:
                chosen = task
        return chosen, blocked

    # -- writing ---------------------------------------------------------

    def _rewrite(
        self,
        task: Task,
        *,
        marker: str,
        claimed: str = "",
        finished: str = "",
        note: str = "",
    ) -> None:
        lines = self._text.splitlines(keepends=True)
        newline = _eol(lines[task.line])
        depends = task.depends_text or "—"
        block = [
            f"- [{marker}] {task.task_id} — {task.title}{newline}",
            f"  - size: {task.size or 'M'}{newline}",
            f"  - depends: {depends}{newline}",
            f"  - done when: {task.done_when}{newline}",
        ]
        if claimed:
            block.append(f"  - claimed: {claimed}{newline}")
        if finished:
            block.append(f"  - finished: {finished}{newline}")
        if note:
            block.append(f"  - note: {note}{newline}")
        lines[task.line : task.end] = block
        text = "".join(lines)
        temporary = self.backlog.with_suffix(self.backlog.suffix + ".tmp")
        temporary.write_text(text, encoding="utf-8", newline="")
        os.replace(temporary, self.backlog)
        self._text = text
        self._tasks = parse_backlog(text)

    def _append_log(self, line: str) -> None:
        if not self.log:
            return
        if not self.log.exists():
            self.log.parent.mkdir(parents=True, exist_ok=True)
            self.log.write_text(
                "# Desktop migration log\n\n"
                "Append-only; written by `scripts\\work.cmd`. One line per claim, "
                "finish or release.\n\n",
                encoding="utf-8",
            )
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write(line.rstrip("\n") + "\n")

    def _job_payload(self, task: Task, *, actor: str, moment: str) -> dict[str, Any]:
        return {
            "task_id": task.task_id,
            "title": task.title,
            "phase": task.phase,
            "size": task.size,
            "done_when": task.done_when,
            "claimed_at": moment,
            "actor": actor,
        }

    def ensure_claim_job(self, task: Task) -> dict[str, Any]:
        """Restore the queue row for a claim the backlog already shows.

        The file is the source of truth: a hand-edited claim, or a jobs table
        restored from an older backup, must not silence the selector.
        """
        identifier = f"mig_{task.task_id}"
        existing = self.store.get(identifier)
        if existing is not None:
            return existing
        moment = task.claimed.split(" by ", 1)[0].strip() or utc_now()
        return self.store.create(
            CLAIM_KIND,
            f"{task.task_id} · {task.title}"[:200],
            job_id=identifier,
            payload=self._job_payload(task, actor="reconciled", moment=moment),
            priority=40,
        )

    def claim(self, task_id: str, *, actor: str = "work-selector", now: str | None = None) -> Task:
        task = self.by_id(task_id)
        if task is None:
            raise BacklogError(f"no task {task_id!r} in {self.backlog}")
        if task.status == "done":
            raise BacklogError(f"{task.task_id} is already done")
        open_task = self.claimed()
        if open_task is not None and open_task.task_id != task.task_id:
            raise BacklogError(
                f"{open_task.task_id} is still claimed "
                f"({open_task.claimed or 'no time recorded'}); finish or release it first"
            )
        done = {item.task_id for item in self.tasks if item.status == "done"}
        unmet = [dep for dep in task.depends if dep not in done]
        if unmet:
            raise BacklogError(f"{task.task_id} depends on unfinished {', '.join(unmet)}")
        moment = now or utc_now()
        stamp = f"{moment} by {actor}"
        self._rewrite(task, marker="~", claimed=stamp, note=task.note)
        identifier = f"mig_{task.task_id}"
        self.store.create(
            CLAIM_KIND,
            f"{task.task_id} · {task.title}"[:200],
            job_id=identifier,
            payload=self._job_payload(task, actor=actor, moment=moment),
            priority=40,
        )
        self.store.progress(
            identifier,
            f"claimed {moment} by {actor}; waiting for an agent to work it",
        )
        self._append_log(f"{moment} CLAIM {task.task_id} by {actor} (job {identifier})")
        self.sync_todo()
        return self.by_id(task.task_id) or task

    def finish(
        self,
        task_id: str,
        note: str,
        *,
        by: str = "",
        now: str | None = None,
    ) -> Task:
        task = self.by_id(task_id)
        if task is None:
            raise BacklogError(f"no task {task_id!r} in {self.backlog}")
        if task.status == "done":
            raise BacklogError(f"{task.task_id} is already done")
        evidence = " ".join(str(note or "").split())
        if len(evidence) < MIN_NOTE:
            raise BacklogError(
                f"a done note is evidence, not a shrug: write at least {MIN_NOTE} characters"
            )
        moment = now or utc_now()
        who = by.strip() or os.environ.get("USERNAME") or "owner"
        stamp = f"{moment} by {who} — {evidence}"
        self._rewrite(task, marker="x", finished=stamp, note=task.note)
        identifier = f"mig_{task.task_id}"
        existing = self.store.get(identifier)
        if existing is not None:
            self.store.finish(
                identifier,
                "ok",
                result={"task_id": task.task_id, "note": evidence, "by": who},
                message=f"done {moment} by {who}",
            )
        self._append_log(f"{moment} DONE {task.task_id} by {who} — {evidence}")
        self.sync_todo()
        return self.by_id(task.task_id) or task

    def release(self, task_id: str, *, why: str = "", now: str | None = None) -> Task:
        task = self.by_id(task_id)
        if task is None:
            raise BacklogError(f"no task {task_id!r} in {self.backlog}")
        if task.status != "claim":
            raise BacklogError(f"{task.task_id} is {task.status}, not claimed")
        moment = now or utc_now()
        reason = " ".join(str(why or "").split()) or "released without a reason"
        self._rewrite(task, marker=" ", note=task.note)
        identifier = f"mig_{task.task_id}"
        if self.store.get(identifier) is not None:
            self.store.finish(
                identifier,
                "cancelled",
                error=reason,
                message=f"released {moment} — {reason}",
            )
        self._append_log(f"{moment} RELEASE {task.task_id} — {reason}")
        self.sync_todo()
        return self.by_id(task.task_id) or task

    # -- the TODO block --------------------------------------------------

    def todo_lines(self) -> list[str]:
        totals = self.totals()
        open_task = self.claimed()
        upcoming, _ = self.select()
        if open_task is not None:
            current = (
                f"claim {open_task.task_id} “{open_task.title}” since "
                f"{open_task.claimed or 'an unrecorded moment'}"
            )
        elif upcoming is not None:
            current = f"next {upcoming.task_id} “{upcoming.title}”"
        else:
            current = "no pending task with satisfied dependencies"
        return [
            f"Desktop migration: {totals['done']}/{totals['total']} done, "
            f"{totals['claim']} claimed — {current}.",
            "Backlog docs\\DESKTOP_MIGRATION_BACKLOG.md · log docs\\DESKTOP_MIGRATION_LOG.md "
            "· selector scripts\\work.cmd tick",
        ]

    def sync_todo(self) -> bool:
        """Rewrite the delimited block in TODO.md. Returns False if absent."""
        if self.todo is None or not self.todo.exists():
            return False
        with self.todo.open("r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        pattern = re.compile(
            re.escape(TODO_BEGIN) + r"\r?\n.*?" + re.escape(TODO_END),
            re.DOTALL,
        )
        if not pattern.search(text):
            return False
        newline = "\r\n" if "\r\n" in text else "\n"
        body = newline.join(self.todo_lines())
        replacement = f"{TODO_BEGIN}{newline}{body}{newline}{TODO_END}"
        self.todo.write_text(pattern.sub(lambda _: replacement, text, count=1), encoding="utf-8", newline="")
        return True


def default_paths(root: Path) -> dict[str, Path]:
    return {
        "backlog": root / "docs" / "DESKTOP_MIGRATION_BACKLOG.md",
        "todo": root / "TODO.md",
        "log": root / "docs" / "DESKTOP_MIGRATION_LOG.md",
    }


def status_line(queue: WorkQueue) -> str:
    totals = queue.totals()
    open_task = queue.claimed()
    if open_task is not None:
        return (
            f"{open_task.task_id} claimed since {open_task.claimed or '?'} — "
            f"{totals['done']}/{totals['total']} done"
        )
    upcoming, _ = queue.select()
    if upcoming is None:
        return f"nothing selectable — {totals['done']}/{totals['total']} done"
    return f"next {upcoming.task_id} “{upcoming.title}” — {totals['done']}/{totals['total']} done"


def dump(task: Task) -> str:
    return json.dumps(task.as_dict(), ensure_ascii=False, indent=2)


def moment() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
