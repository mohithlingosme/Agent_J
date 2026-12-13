"""One unattended run: scrape -> clean/cluster -> a small number of briefs.

The orchestrator is the only entry point Task Scheduler needs. Each stage is
incremental and idempotent, and a failing stage does not throw away the work of
the stages before it. Everything is serialised by three lock files:

``data/logs/journalist/journalist.lock``
    the whole run; a second scheduled run is logged and ignored
``data/logs/scraper/controller.lock``
    any crawl, shared with the manual scraper CLI
``data/logs/ai/generate.lock``
    any model job, shared with ``lexbrief-pipeline generate-briefs``

The model is never called twice concurrently: the AI lock is the same file the
manual brief command takes. Exit codes are ``0`` (ok, ignored, or deliberately
deferred), ``1`` (a stage failed or needs attention) and ``2`` (bad arguments).

Two reliability habits were added after a month of scheduled runs:

* the report is written at run start and after every stage, so a run killed by a
  shutdown leaves an artifact that says how far it got
* :mod:`lexbrief.maintenance` runs under the journalist lock, which proves no
  other run is live, to reclaim orphan locks, abandon dead run rows and cap the
  raw backup growth
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from lexbrief import __version__
from lexbrief import console_guard
from lexbrief import notifications
from lexbrief.ai.client import InsufficientMemory, OllamaError
from lexbrief.ai.gateway import model_client
from lexbrief.ai.generator import generate_pending
from lexbrief.config import Settings
from lexbrief import console_guard
from lexbrief.locks import LockHeld, acquire, release
from lexbrief import maintenance
from lexbrief.power.keep_awake import KeepAwake
from lexbrief.processing.pipeline import process_new
from lexbrief.runlog import append_log
from lexbrief.scraper import controller as scraper_controller
from lexbrief.scraper import raw_store
from lexbrief.scraper.registry import resolve_selection
from lexbrief.storage.repo import Repository, connect
from lexbrief.sysinfo import platform_info, system_memory, utc_now

EXIT_OK = 0
EXIT_ATTENTION = 1
EXIT_USAGE = 2

DEFAULT_BRIEF_LIMIT = 2
SCRAPE_CLEAN = {"ok", "empty"}


@dataclass(frozen=True)
class RunOptions:
    sources: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()
    skip_scrape: bool = False
    skip_process: bool = False
    skip_briefs: bool = False
    limit: int = DEFAULT_BRIEF_LIMIT
    event_ids: tuple[str, ...] = ()
    dry_run: bool = False
    force_lock: bool = False
    keep_awake: bool = True


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _journalist_lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "journalist" / "journalist.lock").resolve()


def _ai_lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "ai" / "generate.lock").resolve()


def _stage(status: str, **detail: Any) -> dict[str, Any]:
    stage: dict[str, Any] = {"status": status}
    stage.update(detail)
    return stage


def _memory() -> dict[str, Any]:
    try:
        return system_memory()
    except OSError as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _guard_stage(
    report: dict[str, Any],
    name: str,
    function,
    *args,
) -> None:
    """A stage must never prevent the report or leave a lock behind."""
    try:
        function(report, *args)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        report["stages"][name].update(_stage("failed", error=message))
        report["errors"].append(f"{name}: {message}")


def _scrape_status(sources: Sequence[dict[str, Any]]) -> str:
    statuses = [source["status"] for source in sources]
    if all(status in SCRAPE_CLEAN for status in statuses):
        return "ok"
    if "ok" in statuses:
        return "partial"
    return "failed"


def _briefs_status(result: dict[str, Any]) -> str:
    if result.get("skipped_low_ram"):
        return "skipped_low_ram"
    if result.get("deferred"):
        # Distinct from "failed": the events are still pending and the next pass will try
        # them, so the stage must not read as a broken generator.
        return "deferred" if not result.get("generated") else "partial"
    if result.get("failed"):
        return "partial" if result.get("generated") else "failed"
    if result.get("requested") == 0:
        return "empty"
    if result.get("generated") == 0:
        return "partial"
    return "ok"


def _scrape_stage(report: dict[str, Any], options: RunOptions, specs, settings: Settings) -> None:
    stage = report["stages"]["scrape"]
    if options.skip_scrape:
        stage.update(_stage("skipped", reason="--skip-scrape"))
        return
    started = time.monotonic()
    try:
        scrape_report = scraper_controller.run_selection(
            specs,
            settings,
            run_id=report["run_id"],
            limit=settings.max_items_per_source,
            reclaim_stale=True,
            progress=False,
        )
    except LockHeld as exc:
        stage.update(_stage("skipped", reason=str(exc), deferred=True))
        return
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        stage.update(_stage("failed", error=message))
        report["errors"].append(f"scrape: {message}")
        return

    sources = scrape_report["sources"]
    stage.update(
        _stage(
            _scrape_status(sources),
            sources=len(sources),
            discovered=sum(source["discovered"] for source in sources),
            stored=sum(source["stored"] for source in sources),
            failures=sum(len(source["failures"]) for source in sources),
            failed_sources=[
                source["name"] for source in sources if source["status"] == "failed"
            ],
            report_file=scrape_report.get("report_file", ""),
            duration_seconds=round(time.monotonic() - started, 2),
        )
    )
    if scrape_report.get("report_error"):
        report["errors"].append(f"scrape report: {scrape_report['report_error']}")


def _process_stage(
    report: dict[str, Any],
    options: RunOptions,
    connection,
    settings: Settings,
    db_error: str,
) -> None:
    stage = report["stages"]["process"]
    if options.skip_process:
        stage.update(_stage("skipped", reason="--skip-process"))
        return
    if connection is None:
        stage.update(_stage("failed", error=db_error or "database unavailable"))
        return

    started = time.monotonic()
    try:
        result = process_new(connection, settings)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        stage.update(_stage("failed", error=message))
        report["errors"].append(f"process: {message}")
        return

    totals = result["totals"]
    stage.update(
        _stage(
            "ok",
            seen=totals["seen"],
            new=totals["new"],
            duplicates=totals["duplicates"],
            skipped=totals["skipped"],
            articles_clustered=totals["articles_clustered"],
            events_created=totals["events_created"],
            articles_in_db=result["articles_in_db"],
            events_in_db=result["events_in_db"],
            duration_seconds=round(time.monotonic() - started, 2),
        )
    )


def _briefs_stage(
    report: dict[str, Any],
    options: RunOptions,
    repo: Repository | None,
    settings: Settings,
    db_error: str,
) -> None:
    stage = report["stages"]["briefs"]
    if options.skip_briefs:
        stage.update(_stage("skipped", reason="--skip-briefs"))
        return
    if repo is None:
        stage.update(_stage("skipped", reason=db_error or "database unavailable"))
        return

    lock = _ai_lock_path(settings)
    try:
        acquire(lock, reclaim_stale=True, label="another brief job")
    except LockHeld as exc:
        stage.update(_stage("skipped", reason=str(exc), deferred=True))
        return
    except OSError as exc:
        message = f"cannot create lock {lock}: {exc}"
        stage.update(_stage("failed", error=message))
        report["errors"].append(f"briefs: {message}")
        return

    # The model lock is the one whose loss matters: a stale ``generate.lock`` makes the next pass
    # skip its briefs, and the only thing standing between two passes and two concurrent model
    # calls. Handing it to the console guard means a session event releases it at once.
    console_guard.register(locks=[lock])

    started = time.monotonic()
    try:
        _run_briefs(report, stage, options, repo, settings, started)
    finally:
        release(lock)


def _run_briefs(
    report: dict[str, Any],
    stage: dict[str, Any],
    options: RunOptions,
    repo: Repository,
    settings: Settings,
    started: float,
) -> None:
    stage["memory_before"] = _memory()
    client = model_client(settings, agent="journalist", stage="brief")
    try:
        status = client.ensure_ready()
    except OllamaError as exc:
        message = str(exc)
        stage.update(
            _stage(
                "skipped",
                reason=message,
                error=message,
                deferred=True,
                duration_seconds=round(time.monotonic() - started, 2),
            )
        )
        report["attention"] = True
        report["errors"].append(f"briefs: {message}")
        append_log(settings, "journalist", f"run={report['run_id']} briefs unavailable: {message}")
        return

    stage["ollama"] = {
        "base_url": status.get("base_url"),
        "version": status.get("version"),
        "model": status.get("model"),
    }
    try:
        # A pre-flight question, not a call: `check_memory` without `may_release` reads
        # free RAM and answers, and never orders the model out of memory to make the
        # answer better. The release (#123) belongs to the transport at the moment it is
        # about to spend the model, because only there is the RAM it frees its own RAM.
        client.check_memory()
    except InsufficientMemory as exc:
        message = str(exc)
        stage.update(
            _stage(
                "skipped_low_ram",
                reason=message,
                error=message,
                deferred=True,
                duration_seconds=round(time.monotonic() - started, 2),
            )
        )
        append_log(settings, "journalist", f"run={report['run_id']} briefs deferred low RAM: {message}")
        return

    try:
        result = generate_pending(
            settings,
            repo,
            limit=options.limit,
            event_ids=list(options.event_ids) or None,
            client=client,
        )
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        stage.update(
            _stage(
                "failed",
                error=message,
                duration_seconds=round(time.monotonic() - started, 2),
            )
        )
        report["errors"].append(f"briefs: {message}")
        return

    _record_briefs(report, stage, result, started=started)


def _record_briefs(
    report: dict[str, Any],
    stage: dict[str, Any],
    result: dict[str, Any],
    *,
    started: float,
) -> None:
    """Turn a ``generate_pending`` report into the stage row, the flags and the messages.

    Split out of :func:`_run_briefs` so the failure semantics can be tested without a model
    server. Two things were wrong when they lived inline:

    * a deferral arrived counted as ``failed``, so the screen said the generator was broken
      when the machine had merely been busy, and nothing flagged that the events were still
      pending rather than retired;
    * the only message ever produced came from ``result["aborted"]``, so a pass whose events
      each failed wrote a stage full of reasons and a ``runs.error`` column of nothing —
      eleven such rows on this install.
    """
    deferred = int(result.get("deferred") or 0)
    events = list(result.get("events") or [])
    stage.update(
        _stage(
            _briefs_status(result),
            requested=result["requested"],
            generated=result["generated"],
            skipped=result["skipped"],
            failed=result["failed"],
            deferred=deferred,
            skipped_low_ram=result.get("skipped_low_ram", 0),
            events=events,
            prompt_versions=result["prompt_versions"],
            duration_seconds=round(time.monotonic() - started, 2),
            memory_after=_memory(),
        )
    )
    if result.get("aborted"):
        stage["error"] = str(result["aborted"])

    if deferred:
        # "The model was not asked" is an attention-worthy fact: the stories survive and
        # will be tried again, but nothing was written and the cause is the machine.
        reason = next(
            (str(event.get("error") or "") for event in events if event.get("status") == "deferred"),
            "",
        )
        report["attention"] = True
        stage["deferred_reason"] = reason
        report["errors"].append(
            f"briefs: {deferred} event(s) stayed pending — the model was not asked"
            + (f": {reason}" if reason else "")
        )
    elif result.get("aborted"):
        report["errors"].append(f"briefs: {result['aborted']}")

    failures = [event for event in events if event.get("status") == "failed"]
    if failures:
        # Named per event, because the counts alone tell an operator nothing to act on.
        listed = "; ".join(
            f"{event.get('event_id', '?')}: {str(event.get('error') or 'no reason given')[:200]}"
            for event in failures[:3]
        )
        more = f" (+{len(failures) - 3} more)" if len(failures) > 3 else ""
        report["errors"].append(f"briefs: {len(failures)} event(s) failed — {listed}{more}")


def _overall_status(report: dict[str, Any]) -> str:
    statuses = [stage["status"] for stage in report["stages"].values()]
    if "failed" in statuses:
        return "failed"
    if "partial" in statuses or report["attention"]:
        return "partial"
    if any(stage.get("deferred") for stage in report["stages"].values()):
        return "skipped"
    return "ok"


def _write_report(settings: Settings, report: dict[str, Any], *, latest: bool = True) -> Path:
    folder = (settings.reports_root / "journalist").resolve()
    path = folder / f"{report['run_id']}.json"
    raw_store.save_json(path, report)
    if latest:
        raw_store.save_json(folder / "latest.json", report)
    return path


def _checkpoint(settings: Settings, report: dict[str, Any]) -> None:
    """Rewrite the per-run report after every stage.

    A run killed by a shutdown or a power plan used to leave no trace at all,
    which is why 78 rows still claimed to be running. Writing the report before
    the first stage and again after each one means the last checkpoint shows
    exactly where the process died. ``latest.json`` is deliberately not touched:
    it should always describe a finished run.
    """
    report["updated_at"] = utc_now()
    try:
        _write_report(settings, report, latest=False)
    except Exception as exc:
        report["checkpoint_errors"].append(f"{type(exc).__name__}: {exc}")


def _note_maintenance(
    settings: Settings, run_id: str, report: dict[str, Any]
) -> None:
    """One log line only when housekeeping actually changed something."""
    locks = report.get("locks") or {}
    runs = report.get("runs") or {}
    backups = report.get("raw_backups") or {}
    parts: list[str] = []
    if locks.get("reclaimed"):
        parts.append(f"locks+{locks['reclaimed']}")
    if runs.get("abandoned"):
        parts.append(f"runs abandoned->{runs['abandoned']}")
    if backups.get("removed_files"):
        parts.append(
            f"raw backups -{backups['removed_files']} "
            f"({round(backups.get('freed_bytes', 0) / 1048576, 1)} MB)"
        )
    if not parts:
        return
    try:
        append_log(settings, "journalist", f"run={run_id} maintenance: {' '.join(parts)}")
    except OSError:
        pass


def _log_line(report: dict[str, Any]) -> str:
    stages = report["stages"]
    scrape = stages["scrape"]
    process = stages["process"]
    briefs = stages["briefs"]
    return (
        f"run={report['run_id']} status={report['status']} "
        f"scrape={scrape['status']} stored={scrape.get('stored', 0)} "
        f"new={process.get('new', 0)} events+={process.get('events_created', 0)} "
        f"briefs={briefs.get('generated', 0)}/{briefs.get('requested', 0)} "
        f"briefs_status={briefs['status']} duration={report['duration_seconds']}s"
    )


REPORT_STAGES = ("scrape", "process", "briefs")


def _new_report(run_id: str, stages: Sequence[str] = REPORT_STAGES) -> dict[str, Any]:
    """The skeleton every run report is built on, shared by the pass and the tests."""
    return {
        "run_id": run_id,
        "status": "running",
        "stages": {name: {"status": "pending"} for name in stages},
        "attention": False,
        "errors": [],
    }


def _ensure_a_failure_has_a_reason(report: dict[str, Any]) -> None:
    """A run that did not finish cleanly must be able to say why, in its own row.

    ``runs.error`` is the only thing the dashboard and ``status`` show for a bad pass, and
    it was filled from ``report["errors"]`` alone. Eleven rows on this install read
    ``failed`` with an empty error, because the reason lived inside
    ``stages.briefs.events`` and no stage-level append happened to fire. This walks the
    stages and, worst case, records that the reason was lost, so a blank is never silent.
    """
    status = str(report.get("status") or "")
    if status in {"ok", "skipped", "dry_run", "ignored", "running"}:
        return
    errors = [str(line).strip() for line in report.get("errors") or [] if str(line).strip()]
    if errors:
        report["errors"] = errors
        return

    stages = report.get("stages") or {}
    silent = [
        name
        for name, stage in stages.items()
        if str((stage or {}).get("status") or "") not in {"ok", "skipped", "empty", "pending"}
    ]
    for name in silent:
        stage = stages[name] or {}
        detail = str(stage.get("error") or stage.get("reason") or "").strip()
        if detail:
            report["errors"].append(f"{name}: {detail}")
        else:
            counts = ", ".join(
                f"{key}={stage[key]}"
                for key in ("requested", "generated", "failed", "deferred", "skipped_low_ram")
                if stage.get(key)
            )
            report["errors"].append(
                f"{name}: status={stage.get('status')} with no reason recorded"
                + (f" ({counts})" if counts else "")
                + " — the stage kept its numbers and lost its message"
            )
    if not report["errors"]:
        report["errors"].append(
            f"run status={status} with no reason recorded by any stage"
            " — check the report file and the run log"
        )


def run_journalist(settings: Settings, options: RunOptions | None = None) -> dict[str, Any]:
    """Run the selected stages and return the report (also written to disk)."""
    options = options or RunOptions()
    run_id = _run_id()
    started_at = utc_now()
    started = time.monotonic()
    report: dict[str, Any] = {
        **_new_report(run_id),
        "version": __version__,
        "command": "run-journalist",
        "started_at": started_at,
        "host": platform_info(),
        "memory_before": _memory(),
        "options": {
            "sources": list(options.sources),
            "domains": list(options.domains),
            "skip_scrape": options.skip_scrape,
            "skip_process": options.skip_process,
            "skip_briefs": options.skip_briefs,
            "limit": options.limit,
            "event_ids": list(options.event_ids),
            "dry_run": options.dry_run,
            "keep_awake": options.keep_awake,
        },
        "checkpoint_errors": [],
        "exit_code": EXIT_OK,
    }

    try:
        specs = resolve_selection(
            list(options.sources),
            list(options.domains),
            select_all=not options.sources and not options.domains,
        )
    except ValueError as exc:
        report.update(status="failed", error=str(exc), exit_code=EXIT_USAGE)
        report["errors"].append(str(exc))
        return report

    if options.dry_run:
        report["plan"] = {
            "sources": [spec.name for spec in specs],
            "stages": {
                "scrape": not options.skip_scrape,
                "process": not options.skip_process,
                "briefs": not options.skip_briefs,
            },
            "brief_limit": options.limit,
            "event_ids": list(options.event_ids),
        }
        report["status"] = "dry_run"
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - started, 2)
        return report

    lock = _journalist_lock_path(settings)
    try:
        acquire(
            lock,
            force=options.force_lock,
            reclaim_stale=True,
            label="another journalist run",
        )
    except LockHeld as exc:
        append_log(settings, "journalist", f"run={run_id} ignored: {exc}")
        print(f"lexbrief journalist: {exc}", file=sys.stderr)
        report.update(status="ignored", error=str(exc), exit_code=EXIT_OK)
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - started, 2)
        return report
    except OSError as exc:
        message = f"cannot create lock {lock}: {exc}"
        append_log(settings, "journalist", f"run={run_id} failed: {message}")
        print(f"lexbrief journalist: {message}", file=sys.stderr)
        report.update(status="failed", error=message, exit_code=EXIT_ATTENTION)
        report["errors"].append(message)
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - started, 2)
        return report

    # Tell the console guard what belongs to this run, and install one if the entry point did not
    # (the scheduled wrapper does; ``python -m lexbrief`` and the panel's job worker do not). On a
    # session event that Python cannot unwind from — a console close, a logoff, a shutdown — the
    # lock is released and the row finished at once, with the cause on the record, instead of hours
    # later by maintenance guessing.
    console_guard.ensure(settings, locks=[lock], run_id=run_id)

    guard: KeepAwake | None = None
    connection = None
    repo: Repository | None = None
    try:
        if options.keep_awake:
            try:
                guard = KeepAwake()
                guard.__enter__()
                report["keep_awake"] = guard.active
            except OSError as exc:
                guard = None
                report["keep_awake"] = False
                report["errors"].append(f"keep-awake unavailable: {exc}")

        db_error = ""
        try:
            connection = connect(settings.database_file)
            repo = Repository(connection)
        except Exception as exc:
            db_error = f"cannot open {settings.database_file}: {exc}"
            report["errors"].append(db_error)

        if repo is not None:
            try:
                repo.start_run(run_id, "run-journalist", started_at)
                console_guard.register(run_id=run_id)
            except Exception as exc:
                report["errors"].append(f"could not record run row: {exc}")

        # Self-healing, and safe to do here because the journalist lock proves no
        # other run is live: a previous run that was killed can still be holding
        # a lock file and a 'running' row, and raw copies grow every cycle.
        try:
            report["maintenance"] = maintenance.run_maintenance(settings, repo)
            _note_maintenance(settings, run_id, report["maintenance"])
        except Exception as exc:
            report["errors"].append(
                f"maintenance: {type(exc).__name__}: {exc}"
            )

        _checkpoint(settings, report)
        _guard_stage(report, "scrape", _scrape_stage, options, specs, settings)
        _checkpoint(settings, report)
        _guard_stage(
            report, "process", _process_stage, options, connection, settings, db_error
        )
        _checkpoint(settings, report)
        _guard_stage(report, "briefs", _briefs_stage, options, repo, settings, db_error)

        status = _overall_status(report)
        report["status"] = status
        _ensure_a_failure_has_a_reason(report)
        report["exit_code"] = EXIT_OK if status in {"ok", "skipped"} else EXIT_ATTENTION
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - started, 2)
        report["memory_after"] = _memory()

        report_path = (settings.reports_root / "journalist" / f"{run_id}.json").resolve()
        report["report_file"] = str(report_path)
        try:
            _write_report(settings, report)
        except Exception as exc:
            message = f"could not write report {report_path}: {exc}"
            report["errors"].append(message)
            report["exit_code"] = EXIT_ATTENTION
            if report["status"] == "ok":
                report["status"] = "partial"
            print(f"lexbrief journalist: {message}", file=sys.stderr)

        try:
            append_log(settings, "journalist", _log_line(report))
        except OSError as exc:
            print(f"lexbrief journalist: could not append the run log: {exc}", file=sys.stderr)
        if repo is not None:
            try:
                notifications.write_pending_notification(
                    settings,
                    repo,
                    new_count=int(report["stages"]["briefs"].get("generated", 0) or 0),
                    run_id=run_id,
                )
            except Exception as exc:
                print(
                    f"lexbrief journalist: could not write pending notification: {exc}",
                    file=sys.stderr,
                )
        if repo is not None:
            try:
                repo.finish_run(
                    run_id,
                    status=report["status"],
                    stats={
                        "stages": {
                            name: stage["status"]
                            for name, stage in report["stages"].items()
                        },
                        "errors": report["errors"],
                    },
                    error="; ".join(report["errors"]),
                    finished_at=report["finished_at"],
                )
            except Exception as exc:
                print(f"lexbrief journalist: could not finish run row: {exc}", file=sys.stderr)
        return report
    finally:
        if guard is not None:
            guard.__exit__(None, None, None)
        if connection is not None:
            connection.close()
        release(lock)


def print_report(report: dict[str, Any]) -> None:
    print(
        f"LexBrief run {report['run_id']} — {report['status']} "
        f"({report.get('duration_seconds', 0)}s)"
    )
    if report["status"] == "ignored":
        print(f"  ignored: {report.get('error', 'another run holds the lock')}")
        return

    if "plan" in report:
        plan = report["plan"]
        print(f"  sources ({len(plan['sources'])}): {', '.join(plan['sources'])}")
        for name, enabled in plan["stages"].items():
            print(f"  {name:<8} {'run' if enabled else 'skip'}")
        print(f"  briefs: at most {plan['brief_limit']}")
        return

    for name in ("scrape", "process", "briefs"):
        stage = report["stages"][name]
        detail = stage.get("reason") or stage.get("error") or ""
        suffix = f" — {detail}" if detail else ""
        print(f"  {name:<8} {stage['status']}{suffix}")
        if name == "scrape" and stage.get("stored") is not None:
            print(
                f"           {stage.get('sources', 0)} source(s), "
                f"{stage.get('stored', 0)} stored, {stage.get('failures', 0)} failure(s)"
            )
        if name == "process" and stage.get("seen") is not None:
            print(
                f"           seen {stage['seen']}, new {stage['new']}, "
                f"duplicates {stage['duplicates']}, events +{stage['events_created']}"
            )
        if name == "briefs" and stage.get("requested") is not None:
            tail = f", deferred {stage['deferred']}" if stage.get("deferred") else ""
            print(
                f"           requested {stage['requested']}, generated "
                f"{stage['generated']}, failed {stage['failed']}, "
                f"low RAM {stage['skipped_low_ram']}{tail}"
            )
            for event in stage.get("events", []):
                if event.get("status") == "ok":
                    print(f"           ok {event['event_id']}: {event.get('headline', '')}")
                elif event.get("status") != "planned":
                    print(
                        f"           {event.get('status')} {event['event_id']}: "
                        f"{event.get('error', '')}"
                    )

    maintenance_report = report.get("maintenance") or {}
    reclaimed = (maintenance_report.get("locks") or {}).get("reclaimed", 0)
    abandoned = (maintenance_report.get("runs") or {}).get("abandoned", 0)
    if reclaimed or abandoned:
        print(
            f"  repaired: {reclaimed} orphan lock(s), {abandoned} abandoned run row(s)"
        )
    freed = (maintenance_report.get("raw_backups") or {}).get("freed_bytes", 0)
    if freed:
        print(f"  disk: {round(freed / 1048576, 1)} MB of expired raw copies removed")
    for error in report.get("checkpoint_errors", []):
        print(f"  checkpoint: {error}")
    if report["errors"]:
        print("  errors:")
        for error in report["errors"]:
            print(f"    {error}")
    if report.get("report_file"):
        print(f"  report: {report['report_file']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_journalist",
        description=(
            "One scheduled LexBrief run: scrape, clean and cluster new articles, "
            "then generate a small number of briefs. With no --source or --domain, "
            "every registered source is scraped."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="NAME",
        help="source name, repeatable or comma-separated",
    )
    parser.add_argument(
        "--domain",
        action="append",
        default=[],
        metavar="DOMAIN",
        help="domain to scrape, repeatable (default: all sources)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_BRIEF_LIMIT,
        metavar="N",
        help=f"briefs to generate this run (default: {DEFAULT_BRIEF_LIMIT})",
    )
    parser.add_argument(
        "--event",
        action="append",
        default=[],
        metavar="ID",
        help="generate a brief for this event id (repeatable)",
    )
    parser.add_argument("--skip-scrape", action="store_true", help="do not crawl")
    parser.add_argument("--skip-process", action="store_true", help="do not ingest raw articles")
    parser.add_argument("--skip-briefs", action="store_true", help="do not call the model")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the resolved plan; no lock, network or file writes",
    )
    parser.add_argument("--force-lock", action="store_true", help="replace a stale journalist lock")
    parser.add_argument(
        "--no-keep-awake",
        action="store_true",
        help="do not call SetThreadExecutionState for the run",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return EXIT_USAGE

    settings = Settings.from_env()
    options = RunOptions(
        sources=tuple(args.source),
        domains=tuple(args.domain),
        skip_scrape=args.skip_scrape,
        skip_process=args.skip_process,
        skip_briefs=args.skip_briefs,
        limit=args.limit,
        event_ids=tuple(args.event),
        dry_run=args.dry_run,
        force_lock=args.force_lock,
        keep_awake=not args.no_keep_awake,
    )
    try:
        report = run_journalist(settings, options)
    except Exception as exc:
        print(f"lexbrief journalist: {type(exc).__name__}: {exc}", file=sys.stderr)
        try:
            append_log(settings, "journalist", f"run failed: {type(exc).__name__}: {exc}")
        except OSError:
            pass
        return EXIT_ATTENTION

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print_report(report)
    return int(report["exit_code"])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
