#!/usr/bin/env python
"""MB9-03: measure Studio page latency and job cost on the owner's 8 GB Windows host.

Run from the project root:

    python scripts/studio_perf.py
    python scripts/studio_perf.py --out <directory>

Everything runs against a fresh temporary data root (the configured live root is
read only to prove it differs and is never opened). The script records, without
estimating:

* host physical memory (total / available / load) and CPU count at the start and end;
* this process's working set, peak working set and private bytes (Windows
  ``GetProcessMemoryInfo``) and the Python allocation peak (``tracemalloc``, measured
  in a separate pass so it does not slow the timed requests);
* for each Studio page: HTTP status, response size and the median / max of five
  timed GETs through the real Flask app and logged-in session;
* for each job: wall time, and the resulting state so a slow job is never mistaken
  for a fast failing one: newsroom run start (to the approval stage), approval
  freeze, newsroom run execute to completion with the mock adapter, database
  backup, and the restore drill;
* the local model probe itself (``GET <OLLAMA_BASE_URL>/api/tags``, 2 s timeout),
  because the Newsroom and Settings pages run it synchronously on every load.

Writes ``studio_perf_evidence.json`` and ``studio_perf_evidence.md`` to ``--out``
(default ``reports/perf``). Exit code 0 only when every check passed. The numbers
are only as idle as the machine is: the host memory figures taken at the start are
printed in the evidence so a busy machine is visible, not hidden.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import statistics
import sys
import tempfile
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief import backup, restore  # noqa: E402
from lexbrief.admin import auth  # noqa: E402
from lexbrief.admin.panel import SESSION_COOKIE, create_app  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402
from lexbrief.studio import approval, experiments, goals, knowledge, newsroom, publishing, secrets  # noqa: E402

PASSWORD = "correct horse battery"
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."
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
NOW_START = "2026-12-17T02:00:00+00:00"
NOW_DUE = "2026-12-17T05:00:00+00:00"
GOAL_TITLE = "Perf run — clicks this week"
EXPERIMENT_NAME = "Perf run experiment"
NOTE_TITLE = "Perf run note"

PAGES: tuple[tuple[str, str], ...] = (
    ("dashboard", "/"),
    ("newsroom", "/studio/newsroom"),
    ("brand", "/studio/brand"),
    ("research", "/studio/research"),
    ("scripts", "/studio/scripts"),
    ("publishing", "/studio/publishing"),
    ("goals", "/studio/goals"),
    ("performance", "/studio/performance"),
    ("operations", "/studio/operations"),
    ("knowledge", "/studio/knowledge"),
    ("settings", "/studio/settings"),
)
PAGE_REPEATS = 5


# -- memory ---------------------------------------------------------------


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def host_memory() -> dict[str, Any]:
    """Physical memory as Windows reports it, or an honest note elsewhere."""
    if os.name != "nt":
        return {"available": False, "note": "GetGlobalMemoryStatusEx is Windows-only"}
    status = _MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {"available": False, "note": "GlobalMemoryStatusEx failed"}
    return {
        "available": True,
        "total_mb": round(status.ullTotalPhys / 1_048_576, 1),
        "avail_mb": round(status.ullAvailPhys / 1_048_576, 1),
        "load_percent": int(status.dwMemoryLoad),
        "commit_total_mb": round(status.ullTotalPageFile / 1_048_576, 1),
        "commit_avail_mb": round(status.ullAvailPageFile / 1_048_576, 1),
    }


def process_memory() -> dict[str, Any]:
    """This process's working set and peak, in MB."""
    if os.name != "nt":
        return {"available": False}
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        ctypes.c_ulong,
    ]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    handle = kernel32.GetCurrentProcess()
    ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
    if not ok:
        return {"available": False, "note": "GetProcessMemoryInfo failed"}
    return {
        "available": True,
        "working_set_mb": round(counters.WorkingSetSize / 1_048_576, 1),
        "peak_working_set_mb": round(counters.PeakWorkingSetSize / 1_048_576, 1),
        "private_mb": round(counters.PagefileUsage / 1_048_576, 1),
        "peak_private_mb": round(counters.PeakPagefileUsage / 1_048_576, 1),
    }


def probe_model_endpoint(base_url: str) -> dict[str, Any]:
    """Time one read-only GET to ``{base_url}/api/tags``, the probe the pages make."""
    import requests

    url = base_url.rstrip("/") + "/api/tags"
    result: dict[str, Any] = {"url": url, "status": None, "ms": None, "error": ""}
    began = time.perf_counter()
    try:
        response = requests.get(url, timeout=2.0)
        result["status"] = response.status_code
    except Exception as exc:  # noqa: BLE001 - record the failure, do not raise
        result["error"] = type(exc).__name__
    result["ms"] = round((time.perf_counter() - began) * 1000.0, 2)
    return result


# -- helpers --------------------------------------------------------------


class _Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def check(self, name: str, condition: bool, detail: Any = "") -> bool:
        self.items.append({"check": name, "ok": bool(condition), "detail": detail})
        return bool(condition)

    @property
    def failed(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item["ok"]]


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    if not match:
        raise RuntimeError("csrf token missing from the login page")
    return match.group(1)


def _sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ms(seconds: float) -> float:
    return round(seconds * 1000.0, 2)


def run_perf(out_dir: Path) -> int:
    publishing.reset_adapters()
    started = time.perf_counter()
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    checks = _Checks()
    pages: list[dict[str, Any]] = []
    jobs: list[dict[str, Any]] = []
    failure = ""
    temp_root = Path("")
    evidence: dict[str, Any] = {}
    app: Any = None

    try:
        live_root = str(Path(Settings.from_env().data_root).resolve())
    except Exception as exc:  # pragma: no cover
        live_root = f"<unreadable: {exc}>"

    host_before = host_memory()
    proc_before = process_memory()
    temp_ctx = tempfile.TemporaryDirectory(prefix="lexbrief-perf-")
    try:
        temp_root = Path(temp_ctx.name).resolve()
        os.environ["LEXBRIEF_DATA_ROOT"] = str(temp_root)
        os.environ["LEXBRIEF_DB_FILE"] = str(temp_root / "perf.db")
        os.environ["LEXBRIEF_MEDIA_ROOT"] = str(temp_root / "media")
        os.environ["LEXBRIEF_LOGS_ROOT"] = str(temp_root / "logs")
        os.environ["LEXBRIEF_REPORTS_ROOT"] = str(temp_root / "reports")
        os.environ["LEXBRIEF_EXPORTS_ROOT"] = str(temp_root / "exports")
        os.environ["LEXBRIEF_SOCIAL_ROOT"] = str(temp_root / "social")
        os.environ["LEXBRIEF_BACKUPS_ROOT"] = str(temp_root / "backups")
        os.environ["LEXBRIEF_ADMIN_ROOT"] = str(temp_root / "admin")
        os.environ["LEXBRIEF_DEPLOY_MODE"] = "none"
        settings = Settings.from_env()
        checks.check(
            "the data root is a fresh temporary directory, not the live one",
            Path(settings.data_root).resolve() == temp_root and temp_root != Path(live_root),
            {"temp": str(temp_root), "live": live_root},
        )

        # -- seeding + jobs on a direct connection -------------------------------
        connection = connect(settings.database_file)
        try:
            began = time.perf_counter()
            first = newsroom.start_newsroom_run(
                connection, settings=settings, input=dict(TOPIC_INPUT), now=NOW_START
            )
            start_ms = _ms(time.perf_counter() - began)
            run = first["run"]
            checks.check(
                "newsroom run start reached the approval stage",
                run["status"] == "awaiting_approval",
                run["status"],
            )
            jobs.append(
                {
                    "job": "newsroom run: start to approval stage",
                    "ms": start_ms,
                    "outcome": run["status"],
                    "peak_working_set_mb": process_memory().get("peak_working_set_mb"),
                }
            )
            context = (run.get("detail") or {}).get("context") or {}

            secrets.set_secret(
                connection,
                settings,
                "mock_token",
                "mock-perf-secret-value-0123456789",
                provider="mock",
                purpose="perf run",
            )
            publishing.register_account(
                connection,
                platform="mock",
                account_name="Mock channel",
                external_account_id="mock-ext-1",
                secret_ref="mock_token",
                scopes=["mock.publish"],
                actor="owner",
            )
            publishing.set_automatic(
                connection, "mock", enabled=True, actor="owner", confirm=True, reason="MB9-03 perf run"
            )
            refs = [{"item_id": context["brief_item_id"], "version": 1}] + [
                {"item_id": sid, "version": 1} for sid in context["script_item_ids"]
            ]
            began = time.perf_counter()
            frozen = approval.freeze_campaign(
                connection,
                context["campaign_id"],
                content_refs=refs,
                platform_targets=["mock"],
                disclosures=[DISCLOSURE],
                media_refs=list(context["media_asset_ids"]),
                schedule_at="2026-12-17T09:30",
                schedule_tz="Asia/Kolkata",
                actor="owner",
            )
            freeze_ms = _ms(time.perf_counter() - began)
            checks.check(
                "approval freeze put the campaign in APPROVED",
                frozen["campaign"]["state"] == "APPROVED",
                frozen["campaign"]["state"],
            )
            jobs.append({"job": "approval freeze", "ms": freeze_ms, "outcome": "APPROVED"})

            adapter = publishing.MockAdapter(outcome="accepted")
            publishing.register_adapter("mock", adapter)
            began = time.perf_counter()
            resumed = newsroom.execute_run(
                connection, str(run["run_id"]), settings=settings, adapter=adapter, now=NOW_DUE
            )
            execute_ms = _ms(time.perf_counter() - began)
            checks.check(
                "newsroom run execute completed and sent once",
                resumed["run"]["status"] == "completed" and len(adapter.sent) == 1,
                {"status": resumed["run"]["status"], "sent": len(adapter.sent)},
            )
            jobs.append(
                {
                    "job": "newsroom run: execute approved run to completion",
                    "ms": execute_ms,
                    "outcome": resumed["run"]["status"],
                    "peak_working_set_mb": process_memory().get("peak_working_set_mb"),
                }
            )

            goal = goals.create_goal(
                connection,
                title=GOAL_TITLE,
                measurement_source="manual: MB9-03 perf fixture",
                metric="clicks",
                unit="count",
                target_value=500,
                now=NOW_START,
            )
            goals.record_measurement(connection, goal["goal_id"], value=150, method="manual", now=NOW_START)
            experiments.create_experiment(
                connection,
                name=EXPERIMENT_NAME,
                hypothesis="A representative experiment row renders on the performance page.",
                metric="clicks",
                now=NOW_START,
            )
            knowledge.upsert_entry(
                connection,
                kind="note",
                title=NOTE_TITLE,
                body="Written before the page measurements so the knowledge page has a row to render.",
                actor="owner",
                now=NOW_START,
            )
            seeded = {
                table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]  # noqa: S608
                for table in (
                    "workflow_runs",
                    "workflow_stages",
                    "agent_runs",
                    "content_items",
                    "knowledge_entries",
                    "goals",
                    "experiments",
                    "publications",
                    "audit_logs",
                )
            }
        finally:
            connection.close()

        db_file = Path(settings.database_file)
        db_bytes = db_file.stat().st_size if db_file.is_file() else 0
        wal = Path(str(db_file) + "-wal")
        wal_bytes = wal.stat().st_size if wal.is_file() else 0

        # -- pages through the real app -----------------------------------------
        app = create_app(settings)
        app.testing = True
        app.config["STUDIO_ENV_PATH"] = str(temp_root / "studio.env")
        client = app.test_client()
        client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
        auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
        login_page = client.get("/login")
        login = client.post(
            "/login",
            data={"csrf": _token(login_page.text), "admin_id": "editor", "password": PASSWORD},
        )
        checks.check(
            "the admin session was created for the page measurements",
            login.status_code == 302 and client.get_cookie(SESSION_COOKIE) is not None,
            login.status_code,
        )

        page_phase_started = time.perf_counter()
        for label, route in PAGES:
            warm = client.get(route)
            timings: list[float] = []
            size = 0
            for _ in range(PAGE_REPEATS):
                began = time.perf_counter()
                response = client.get(route)
                timings.append((time.perf_counter() - began) * 1000.0)
                size = len(response.data)
            pages.append(
                {
                    "page": label,
                    "route": route,
                    "status": warm.status_code,
                    "bytes": size,
                    "median_ms": round(statistics.median(timings), 2),
                    "min_ms": round(min(timings), 2),
                    "max_ms": round(max(timings), 2),
                    "samples_ms": [round(t, 2) for t in timings],
                }
            )
            checks.check(
                f"page {label} answered 200",
                warm.status_code == 200 and response.status_code == 200,
                warm.status_code,
            )
        page_phase_ms = _ms(time.perf_counter() - page_phase_started)
        proc_after_pages = process_memory()

        # Allocation peak in a separate pass: tracemalloc slows Python, so it must not be
        # active while the timings above are taken.
        tracemalloc.start()
        for _label, route in PAGES:
            client.get(route)
        _, traced_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # -- backup and restore drill jobs --------------------------------------
        began = time.perf_counter()
        backup_path = backup.backup_database(settings, reason="MB9-03 perf run")
        backup_ms = _ms(time.perf_counter() - began)
        backup_size = Path(backup_path).stat().st_size
        checks.check("the backup job produced a file", Path(backup_path).is_file(), str(backup_path))
        jobs.append(
            {
                "job": "database backup (SQLite online backup API)",
                "ms": backup_ms,
                "outcome": f"{backup_size} bytes",
            }
        )
        backup_sha = _sha256_file(Path(backup_path))

        began = time.perf_counter()
        drill = restore.rehearse(settings)
        drill_ms = _ms(time.perf_counter() - began)
        checks.check("the restore drill reported ok", bool(drill.get("ok")), drill.get("refusals"))
        checks.check(
            "the restore drill left the backup file byte-identical",
            _sha256_file(Path(backup_path)) == backup_sha,
            backup_sha,
        )
        jobs.append(
            {
                "job": "restore drill (rehearse on the backup just taken)",
                "ms": drill_ms,
                "outcome": "ok" if drill.get("ok") else "FAILED",
                "schema_version": (drill.get("rebuilt") or {}).get("schema_version"),
                "missing_tables": (drill.get("rebuilt") or {}).get("missing_tables"),
            }
        )

        host_after = host_memory()
        proc_end = process_memory()
        total_seconds = round(time.perf_counter() - started, 2)

        # The Newsroom and Settings pages call envsettings.connection_checks on every load,
        # which does a live GET to OLLAMA_BASE_URL/api/tags with a 2 s timeout. Time that
        # probe directly, and the same probe over 127.0.0.1, so the ~2 s page time can be
        # attributed by measurement rather than guessed.
        base_url = str(settings.ollama_base_url)
        probes = [probe_model_endpoint(base_url)]
        if "localhost" in base_url:
            probes.append(probe_model_endpoint(base_url.replace("localhost", "127.0.0.1")))
        checks.check(
            "the local model probe was measured",
            bool(probes) and all(item["ms"] is not None for item in probes),
            probes,
        )

        evidence = {
            "schema": "mohithbrief-performance-evidence-v1",
            "mb": "MB9-03",
            "generated_at": generated_at,
            "machine": {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "cpu_count": os.cpu_count(),
                "host_memory_before": host_before,
                "host_memory_after": host_after,
            },
            "isolation": {
                "temp_root": str(temp_root),
                "live_root": live_root,
                "live_root_opened_for_writing": False,
                "external_network_calls": 0,
                "local_model_probes": len(probes),
                "model_calls": 0,
            },
            "local_model_probe": {
                "called_by": "envsettings.connection_checks on /studio/newsroom and /studio/settings",
                "base_url_setting": base_url,
                "timeout_seconds": 2.0,
                "runs": probes,
            },
            "seed": {
                "topic": TOPIC_INPUT["title"],
                "adapter": "mock (accepted)",
                "rows": seeded,
                "db_bytes": db_bytes,
                "wal_bytes": wal_bytes,
            },
            "pages": {
                "repeats": PAGE_REPEATS,
                "phase_ms": page_phase_ms,
                "items": pages,
            },
            "jobs": jobs,
            "process_memory": {
                "before": proc_before,
                "after_pages": proc_after_pages,
                "end": proc_end,
                "python_traced_peak_mb": round(traced_peak / 1_048_576, 2),
            },
            "total_seconds": total_seconds,
        }
    except Exception as exc:  # noqa: BLE001 - the evidence file must say what went wrong
        failure = f"{type(exc).__name__}: {exc}"
    finally:
        # The Flask app keeps a long-lived job-queue connection (registered with atexit for
        # the real server); on Windows an open handle stops the temp folder from being
        # removed, so close it here before cleaning up.
        if app is not None:
            held = (app.extensions.get("lexbrief") or {}).get("job_connection")
            if held is not None:
                try:
                    held.close()
                except Exception:  # noqa: BLE001
                    pass
        temp_ctx.cleanup()

    passed = not failure and not checks.failed
    evidence["checks"] = checks.items
    evidence["failure"] = failure
    evidence["result"] = "pass" if passed else "fail"
    evidence["checks_passed"] = sum(1 for item in checks.items if item["ok"])
    evidence["checks_total"] = len(checks.items)

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "studio_perf_evidence.json"
    md_path = out_dir / "studio_perf_evidence.md"
    json_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

    lines: list[str] = []
    lines.append("# MB9-03 — Studio pages and jobs on the owner's host: recorded measurements")
    lines.append("")
    lines.append(
        "Generated by `scripts/studio_perf.py` from an actual run on a fresh temporary data root; "
        "every number below was measured in that run."
    )
    lines.append("")
    lines.append(f"- Generated at (UTC): {generated_at}")
    lines.append(f"- Result: **{evidence['result'].upper()}** — {evidence['checks_passed']} of {evidence['checks_total']} checks passed")
    lines.append(f"- Total time: {evidence['total_seconds']} s")
    machine = evidence["machine"]
    hb = machine["host_memory_before"]
    ha = machine["host_memory_after"]
    lines.append(f"- Host: {machine['platform']} · Python {machine['python']} · {machine['cpu_count']} logical CPUs")
    if hb.get("available"):
        lines.append(
            f"- Host memory at start: {hb['total_mb']} MB total, {hb['avail_mb']} MB available, "
            f"{hb['load_percent']}% in use; at end: {ha.get('avail_mb')} MB available, {ha.get('load_percent')}% in use"
        )
    else:
        lines.append(f"- Host memory: {hb.get('note', 'unavailable')}")
    lines.append(
        f"- Isolation: temp root `{evidence['isolation']['temp_root']}`; the configured live root "
        f"`{live_root}` was not opened; no external network calls; the only HTTP requests are the "
        f"local model probes below · model calls 0"
    )
    lines.append(
        f"- Seed: one newsroom run ({TOPIC_INPUT['title']}) taken through approval and a mock publish, "
        f"plus one goal, measurement, experiment and knowledge note; rows {json.dumps(evidence['seed']['rows'])}; "
        f"database {evidence['seed']['db_bytes']} bytes, WAL {evidence['seed']['wal_bytes']} bytes at page time"
    )
    lines.append("")
    lines.append("## Studio pages")
    lines.append("")
    lines.append(f"One warm-up GET, then {PAGE_REPEATS} timed GETs per page through the real Flask app as a logged-in admin.")
    lines.append("")
    lines.append("| Page | Route | Status | Bytes | Median ms | Min ms | Max ms |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for item in evidence.get("pages", {}).get("items", []):
        lines.append(
            f"| {item['page']} | `{item['route']}` | {item['status']} | {item['bytes']:,} | "
            f"{item['median_ms']} | {item['min_ms']} | {item['max_ms']} |"
        )
    if evidence.get("pages"):
        lines.append("")
        lines.append(f"Whole page phase (login excluded, 11 pages × {PAGE_REPEATS} timed GETs plus warm-ups): {evidence['pages']['phase_ms']} ms.")
    lines.append("")
    lines.append("## Jobs")
    lines.append("")
    lines.append("| Job | Time ms | Outcome |")
    lines.append("| --- | --- | --- |")
    for item in evidence.get("jobs", []):
        lines.append(f"| {item['job']} | {item['ms']} | {item.get('outcome', '')} |")
    lines.append("")
    probe = evidence.get("local_model_probe") or {}
    probe_runs = probe.get("runs") or []
    lines.append("## Local model probe (what the Newsroom and Settings pages wait on)")
    lines.append("")
    lines.append(
        "`envsettings.connection_checks`, called by `/studio/newsroom` and `/studio/settings` on every "
        f"load, issues a live `GET <OLLAMA_BASE_URL>/api/tags` with a {probe.get('timeout_seconds')} s "
        f"timeout. Setting in this run: `{probe.get('base_url_setting')}`. Timed directly:"
    )
    lines.append("")
    lines.append("| URL | Status | Time ms |")
    lines.append("| --- | --- | --- |")
    for item in probe_runs:
        status = item["status"] if item.get("status") is not None else (item.get("error") or "no answer")
        lines.append(f"| `{item['url']}` | {status} | {item['ms']} |")
    lines.append("")
    lines.append("## Process memory (this Python process)")
    lines.append("")
    mem = evidence.get("process_memory", {})
    before = mem.get("before", {})
    after = mem.get("after_pages", {})
    end = mem.get("end", {})
    lines.append("| Point | Working set MB | Peak working set MB | Private MB |")
    lines.append("| --- | --- | --- | --- |")
    for label, moment in (("before seeding", before), ("after pages", after), ("end of run", end)):
        lines.append(
            f"| {label} | {moment.get('working_set_mb', '')} | {moment.get('peak_working_set_mb', '')} | {moment.get('private_mb', '')} |"
        )
    lines.append("")
    lines.append(
        f"Python allocation peak over one extra pass of all pages (`tracemalloc`, kept out of the "
        f"timed loop because it slows Python): {mem.get('python_traced_peak_mb')} MB."
    )
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    lines.append("| Check | Result | Detail |")
    lines.append("| --- | --- | --- |")
    for item in evidence.get("checks", []):
        detail = json.dumps(item["detail"], ensure_ascii=False) if item["detail"] not in ("", None) else ""
        detail = detail.replace("|", "\\|")
        lines.append(f"| {item['check']} | {'pass' if item['ok'] else 'FAIL'} | {detail} |")
    if failure:
        lines.append("")
        lines.append(f"Failure: {failure}")
    lines.append("")
    lines.append("## What these measurements are and are not")
    lines.append("")
    lines.append(
        "- They are wall-clock timings and Windows process-memory counters from one run on this machine, "
        "with the host memory figures taken at the start and end so a busy machine is visible."
    )
    lines.append(
        "- They use Flask's test client in-process (not a browser or a separate server process), so they "
        "measure server-side rendering and database work, not browser paint or network transfer."
    )
    lines.append(
        "- They do not measure the local model: the mock adapter and the deterministic newsroom executor "
        "make no model call, and model latency is bounded separately by the gateway's single-call queue."
    )
    lines.append(
        "- The live database and the live data root were not opened; the temporary data root was removed afterwards."
    )
    if len(probe_runs) == 2:
        lines.append(
            f"- The slow two-page reading is attributed by measurement, not guessed: the same probe took "
            f"{probe_runs[0]['ms']} ms over `localhost` and {probe_runs[1]['ms']} ms over `127.0.0.1`. "
            "Newsroom and Settings pay this probe synchronously on every load; fixing that (loopback "
            "address in the setting, a cached probe, or a shorter timeout) is a product change and was "
            "not made in this measurement."
        )
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"result: {'pass' if passed else 'fail'} ({evidence['checks_passed']}/{evidence['checks_total']} checks) in {evidence['total_seconds']}s")
    for item in evidence["checks"]:
        print(f"  [{'pass' if item['ok'] else 'FAIL'}] {item['check']}")
    for item in pages:
        print(f"  page {item['page']:<11} {item['route']:<22} {item['status']} {item['bytes']:>7} bytes  median {item['median_ms']:>7} ms  max {item['max_ms']:>7} ms")
    for item in jobs:
        print(f"  job  {item['job']:<48} {item['ms']:>8} ms  {item.get('outcome', '')}")
    if failure:
        print(f"failure: {failure}")
    print(f"wrote {json_path} ({json_path.stat().st_size} bytes)")
    print(f"wrote {md_path} ({md_path.stat().st_size} bytes)")
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MB9-03 Studio page and job measurements")
    parser.add_argument(
        "--out",
        default=str(PROJECT_ROOT / "reports" / "perf"),
        help="directory for the evidence files (default: reports/perf)",
    )
    args = parser.parse_args(argv)
    return run_perf(Path(args.out).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
