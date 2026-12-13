"""The boot path: can the next pass run, and what does it cost to start this platform?

Phase 8 asks two questions that no earlier phase answered. *Is the machine fast enough* — which was
answered in Phase 0 by planning against estimates, and never re-measured against the platform that
now exists. *Does the machine come up ready* — which nothing checked at all: the journalist pass runs
from Task Scheduler, Ollama runs from a Startup-folder shortcut, and the task is registered to the
owner's logon session, so the chain from a cold power button to a brief on the panel has never been
walked as a whole.

This module walks it, and reports in three verbs.

``check``
    Readiness only. Every item is answered from the filesystem, the registry-free ``schtasks``
    query, or the stored provider row. It contacts no model and writes nothing, so it is safe to
    run while a pass is in flight — which is exactly when it is useful.

``bench``
    Timings, measured the way the platform measures anything else: against a copy of the live
    database, never the live one. Cold starts, the import chain, the database open, the panel boot,
    and the free-memory delta each command causes.

``path``
    The chain itself, in order, with what each link depends on and how to see it. Written out
    because the answer to "why did nothing happen after the laptop was recharged and reopened"
    required knowing that Ollama starts from a *user* Startup folder, so a machine that boots and
    stays at the sign-in screen has no model to ask.

``bench`` measures the platform's own start costs and prints them; it writes no file and calls no model.
The model benchmark that writes ``docs/benchmarks/bench_<host>_<stamp>.json`` is
``scripts\\bench_deepseek.cmd``, and it is the one that unloads the model between cases — see RUNBOOK §6.1
before running either beside a scheduled pass.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_ATTENTION = 1
EXIT_USAGE = 2

#: The gateway's own default, mirrored rather than imported so that a readiness check does not
#: have to pay for ``lexbrief.ai.gateway`` — and the ``requests`` import behind it — to answer a
#: question about a column in the database. See ``lexbrief/ai/gateway.py:283``.
PROVIDER_RETRY_MINUTES = 30.0

TASK_NAME = "LexBrief Journalist"
OLLAMA_STARTUP_SHORTCUT = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Startup"
    / "Ollama.lnk"
)
LOCK_PATHS = (
    "journalist/journalist.lock",
    "scraper/controller.lock",
    "ai/generate.lock",
)

#: What a cold start is worth, in the units the rest of the platform already uses.
COMMANDS: tuple[tuple[str, list[str], int], ...] = (
    ("python -c pass", ["-c", "pass"], 5),
    ("import lexbrief", ["-c", "import lexbrief"], 3),
    ("import lexbrief.orchestrator", ["-c", "import lexbrief.orchestrator"], 3),
    ("lexbrief --show-config", ["-m", "lexbrief", "--show-config"], 3),
)


# ---------------------------------------------------------------------------
# small helpers


def _free_mb() -> float | None:
    from lexbrief.sysinfo import system_memory

    return system_memory().get("available_mb")


def _stamp() -> str:
    """UTC with an explicit offset — the form every timestamp in this platform's reports uses.

    Both the bench and the check report are artifacts that end up beside ``runs.started_at`` and
    ``journalist.log`` lines, and those are written by :func:`lexbrief.storage.repo.utc_now`. A
    ``…Z`` stamp means the same instant but sorts and parses differently, so the reports say the
    same thing the database says.
    """
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(cmd: list[str], *, cwd: Path | None = None, timeout: float = 60.0) -> str:
    return _decode(_run_bytes(cmd, cwd=cwd, timeout=timeout))


def _run_bytes(cmd: list[str], *, cwd: Path | None = None, timeout: float = 60.0) -> bytes:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd or PROJECT_ROOT),
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}".encode("utf-8")
    return proc.stdout or b""


def _decode(raw: bytes) -> str:
    """Decode a Windows tool's stdout, which is UTF-16 for some verbs and the OEM page for others.

    ``schtasks /xml`` writes UTF-16LE with a byte-order mark and ``schtasks /fo list`` does not, so
    guessing by trying UTF-16 first turns the second into mojibake that still decodes cleanly.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    if b"\x00" in raw[:64]:
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8", "replace")


def _namespaces(root: ET.Element) -> str:
    """The Task Scheduler XML carries a default namespace; strip it so the paths below stay short."""
    tag = root.tag
    return tag[: tag.index("}") + 1] if tag.startswith("{") else ""


def _row(verdict: str, name: str, detail: str, *, action: str = "") -> dict[str, Any]:
    return {"name": name, "verdict": verdict, "detail": detail, "action": action}


def _worst(rows: Iterable[dict[str, Any]]) -> str:
    verdicts = [str(row.get("verdict", "")) for row in rows]
    for grade in ("fail", "warn"):
        if grade in verdicts:
            return grade
    return "ok"


# ---------------------------------------------------------------------------
# the Windows boot path


def task_registration(task_name: str = TASK_NAME) -> dict[str, Any]:
    """The scheduled task as the system actually has it, not as the installer meant it.

    Read from ``schtasks /query /xml`` because that is the only view that shows
    ``LogonType`` — and ``LogonType`` is the field that decides whether a console event can end a
    pass. ``install_journalist_task.ps1`` asks for ``S4U``; a task that ends up registered
    ``InteractiveToken`` runs inside the owner's session and dies with it.
    """
    xml = _run(["schtasks", "/query", "/tn", task_name, "/xml"])
    if "<Task" not in xml:
        return {
            "registered": False,
            "detail": xml.strip().splitlines()[0][:160] if xml.strip() else "no output",
        }
    try:
        root = ET.fromstring(xml.strip().lstrip("\ufeff\x00"))
    except ET.ParseError as exc:
        return {"registered": False, "detail": f"unparseable XML: {exc}"}

    prefix = _namespaces(root)

    def text(path: str) -> str:
        parts = [part for part in path.split("/") if part and part != "."]
        qualified = "/".join(prefix + part for part in parts)
        node = root.find(qualified) if prefix else root.find(path)
        return (node.text or "").strip() if node is not None else ""

    logon_type = text("./Principals/Principal/LogonType")
    return {
        "registered": True,
        "logon_type": logon_type,
        "session_bound": logon_type in {"Interactive", "InteractiveToken"},
        "run_level": text("./Principals/Principal/RunLevel") or "Limited",
        "command": text("./Actions/Exec/Command"),
        "arguments": text("./Actions/Exec/Arguments"),
        "working_directory": text("./Actions/Exec/WorkingDirectory"),
        "execution_time_limit": text("./Settings/ExecutionTimeLimit") or "PT72H (default)",
        "multiple_instances": text("./Settings/MultipleInstancesPolicy") or "Parallel",
        "start_when_available": text("./Settings/StartWhenAvailable") == "true",
        "stop_on_battery": text("./Settings/StopIfGoingOnBatteries") == "true",
        "disallowed_on_battery": text("./Settings/DisallowStartIfOnBatteries") == "true",
        "restart_count": text("./Settings/RestartOnFailure/Count") or "0",
        "detail": "",
    }


def task_last_result(task_name: str = TASK_NAME) -> dict[str, Any]:
    """``Last Run Time`` / ``Last Result`` from the verbose query, parsed out of the list form."""
    out = _run(["schtasks", "/query", "/tn", task_name, "/fo", "list", "/v"])
    fields: dict[str, str] = {}
    for line in out.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    raw = fields.get("Last Result", fields.get("Last Task Result", ""))
    code: int | None = None
    try:
        code = int(raw)
    except ValueError:
        code = None
    return {
        "last_run": fields.get("Last Run Time", ""),
        "next_run": fields.get("Next Run Time", ""),
        "last_result_raw": raw,
        "last_result": f"0x{code & 0xFFFFFFFF:08X}" if code is not None else "",
        "meaning": {
            0x00000000: "the pass ran and returned 0",
            0xC000013A: (
                "STATUS_CONTROL_C_EXIT — the process was ended by a console or session event; "
                "see the RUNBOOK, and scripts\\startup.cmd check for the session binding"
            ),
            0x00000001: "the pass returned 1 (attention: something in the run needs a look)",
            0x00000102: "the pass is still running",
            0x80070005: "access denied launching it",
        }.get(code & 0xFFFFFFFF if code is not None else -1, ""),
    }


def last_log_line(
    settings: Any, stage: str, needle: str, *, window: int = 65536
) -> str:
    """The newest line in ``logs_root/<stage>.log`` containing *needle*, or an empty string.

    Only the tail is read: these logs are append-only and an operator runs this while a pass is
    writing to them, so the question is always about the last few kilobytes.
    """
    try:
        path = Path(settings.logs_root) / f"{stage}.log"
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - window))
            chunk = handle.read()
    except (OSError, AttributeError):
        return ""
    for line in reversed(chunk.splitlines()):
        if needle in line:
            return line.strip()
    return ""


#: The process that actually holds the model in RAM. Ollama has shipped it under two names: the
#: Windows tray app used ``ollama_llama_server.exe``, and 0.40.18 — the build on this machine —
#: spawns ``llama-server.exe`` instead. Confirmed live on 2026-12-12 during a pass: the old name
#: matched nothing while a 5 GB ``llama-server.exe`` was resident. A check that only knows the old
#: name reports a warm model as cold, which is the one thing this link has to get right.
MODEL_PROCESS_NAMES = ("ollama_llama_server", "llama-server")


def model_process(listing: str) -> str:
    """The resident model process name in a ``tasklist`` listing, or ``""`` when there is none."""
    lowered = listing.lower()
    for name in MODEL_PROCESS_NAMES:
        if name in lowered:
            return f"{name}.exe"
    return ""


def boot_inventory() -> list[dict[str, Any]]:
    """What has to be true after a cold boot before a pass can do anything."""
    shortcut = OLLAMA_STARTUP_SHORTCUT.exists()
    listing = _run(["tasklist", "/fo", "csv", "/nh"]).lower()
    ollama_up = "ollama.exe" in listing
    task = task_registration()
    links = [
        {
            "step": 1,
            "link": "Windows logon",
            "state": "assumed",
            "depends_on": "the owner signing in — nothing below runs before it",
            "how_to_see": "this platform installs no service and no boot task",
        },
        {
            "step": 2,
            "link": "Ollama tray app starts",
            "state": "present" if shortcut else "absent",
            "depends_on": f"a shortcut in the user's Startup folder ({OLLAMA_STARTUP_SHORTCUT})",
            "how_to_see": 'tasklist /fi "imagename eq ollama.exe"',
        },
        {
            "step": 3,
            "link": "127.0.0.1:11434 answers",
            "state": "answering" if ollama_up else "not answering",
            "depends_on": "step 2 — the port belongs to the tray app, not to a service",
            "how_to_see": "scripts\\providers.cmd --dry-run --provider ollama",
        },
        {
            "step": 4,
            "link": "the model is loaded",
            "state": "warm" if model_process(listing) else "cold",
            "depends_on": "free RAM at the moment of the first call; nothing keeps it warm",
            "how_to_see": 'tasklist /fi "imagename eq llama-server.exe"',
        },
        {
            "step": 5,
            "link": f"scheduled task {TASK_NAME} fires",
            "state": "registered" if task.get("registered") else "not registered",
            "depends_on": "a registered task"
            + (
                f", which runs in the owner's logon session ({task.get('logon_type')})"
                if task.get("session_bound")
                else ""
            ),
            "how_to_see": f'schtasks /query /tn "{TASK_NAME}" /fo list /v',
        },
    ]
    if task.get("registered"):
        links.append(
            {
                "step": 6,
                "link": "the runner takes its locks",
                "state": "ready",
                "depends_on": f"{task.get('working_directory')} with .venv\\Scripts\\python.exe present",
                "how_to_see": "scripts\\startup.cmd check --only locks,interpreter",
            }
        )
    return links


# ---------------------------------------------------------------------------
# bench


def _time_command(
    argv: list[str],
    *,
    env: dict[str, str],
    repeat: int = 3,
    sample_memory: bool = True,
) -> dict[str, Any]:
    """Wall time plus the largest drop in free memory seen while the command ran."""
    durations: list[float] = []
    drops: list[float] = []
    codes: list[int] = []
    tails: list[str] = []
    for _ in range(max(1, repeat)):
        before = _free_mb() if sample_memory else None
        started = time.perf_counter()
        proc = subprocess.Popen(
            argv,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        low = before
        while proc.poll() is None:
            if sample_memory:
                now = _free_mb()
                if now is not None and (low is None or now < (low or now)):
                    low = now
            time.sleep(0.05)
        out = (proc.communicate()[0] or b"").decode("utf-8", "replace")
        elapsed = time.perf_counter() - started
        durations.append(round(elapsed, 3))
        codes.append(int(proc.returncode or 0))
        tails.append(out.strip().splitlines()[-1][:120] if out.strip() else "")
        if before is not None and low is not None:
            drops.append(round(before - low, 1))
    return {
        "command": " ".join(argv[1:]),
        "runs": len(durations),
        "seconds_fastest": min(durations),
        "seconds_median": statistics.median(durations),
        "seconds_slowest": max(durations),
        "free_mb_dropped_median": statistics.median(drops) if drops else None,
        "exit_codes": sorted(set(codes)),
        "last_line": tails[-1] if tails else "",
    }


def _make_copy(source: Path, destination: Path) -> dict[str, Any]:
    """A working copy through the online backup API, because a file copy would be a checkpoint."""
    import sqlite3

    destination.parent.mkdir(parents=True, exist_ok=True)
    for stale in destination.parent.glob(f"{destination.stem}.db*"):
        try:
            stale.unlink()
        except OSError:
            pass
    started = time.perf_counter()
    src = sqlite3.connect(f"file:{Path(source).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(destination))
    with dst:
        src.backup(dst)
    elapsed = round(time.perf_counter() - started, 3)
    src.close()
    dst.close()
    return {"seconds": elapsed, "bytes": destination.stat().st_size}


def import_breakdown(limit: int = 12) -> list[dict[str, Any]]:
    """Where the import time goes, from ``python -X importtime``.

    The cumulative column of ``importtime`` is already microseconds and is nested, so a module's
    figure includes everything it pulled in; the ranking answers "what would I stop paying for",
    not "what is expensive by itself".
    """
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-X", "importtime", "-c", "import lexbrief.orchestrator"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
    )
    rows: list[dict[str, Any]] = []
    for line in (proc.stderr or b"").decode("utf-8", "replace").splitlines():
        parts = line.split("|")
        if len(parts) != 3:
            continue
        try:
            rows.append(
                {
                    "module": parts[2].strip(),
                    "cumulative_ms": round(int(parts[1].strip()) / 1000.0, 1),
                }
            )
        except ValueError:
            continue
    rows.sort(key=lambda row: -row["cumulative_ms"])
    return rows[:limit]


def in_process_cost(statement: str) -> dict[str, Any]:
    """Time and free-memory cost of one import, measured inside the process that pays it."""
    probe = (
        "import json,time,sys;"
        "sys.path.insert(0, r'{root}');"
        "from lexbrief.sysinfo import system_memory, process_memory;"
        "t=time.perf_counter(); a=system_memory()['available_mb']; r=process_memory();"
        "exec({statement!r}); e=time.perf_counter()-t;"
        "b=system_memory()['available_mb']; p=process_memory();"
        "print(json.dumps({{'seconds': round(e,3),"
        "'free_mb_before': a, 'free_mb_after': b,"
        "'free_mb_dropped': round(a-b,1),"
        "'working_set_mb': p.get('working_set_mb'),"
        "'working_set_grew_mb': round((p.get('working_set_mb') or 0)-(r.get('working_set_mb') or 0),1)}}))"
    ).format(root=str(PROJECT_ROOT), statement=statement)
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", probe],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
    )
    text = (proc.stdout or b"").decode("utf-8", "replace").strip().splitlines()
    try:
        return json.loads(text[-1])
    except (ValueError, IndexError):
        return {"error": (text or [(proc.stderr or b"").decode("utf-8", "replace")])[-1][:200]}


def panel_boot(port: int = 8794, *, database: Path | None = None) -> dict[str, Any]:
    """Process start to first byte on ``/login``, and ten subsequent request latencies.

    Runs in the current process against a sandbox data root so nothing here can touch the live
    panel or its credential file. The sandbox needs an admin of its own — ``serve()`` refuses to
    start without one, and the first run of this probe proved that is not a hypothetical: it waited
    out its whole 30-second deadline on a port whose listener had already exited, and recorded
    ``boot_seconds: null``. So a random-password admin is written under the sandbox (``.scratch`` is
    gitignored, and the live ``admin.json`` is never read or copied) and the boot is then a real
    measurement. ``serve()`` has no shutdown handle, so the port stays bound for the life of this
    process and is released when it exits; ``8794`` is hardcoded and is not the live panel's
    ``admin_port`` (8790 by default), so the two can never be confused for each other. Called without a
    ``database`` it returns a refused row: the sandbox is the whole point, and the environment it sets
    is left set, because ``serve()`` reads settings on every request and restoring them under a live
    listener would repoint the probe's own panel at the production database.
    """
    import secrets
    import threading

    from lexbrief.admin import auth
    from lexbrief.admin.panel import serve
    from lexbrief.config import Settings

    if database is None:
        # This branch used to fall back to ``PROJECT_ROOT / "data"`` — the live tree. With the
        # sandbox-admin provisioning below, that fallback meant a direct call to ``panel_boot()`` on a
        # machine whose live ``admin.json`` had gone missing would write a ``bench`` admin credential
        # next to the real one and start a panel against the production database, in a function whose
        # docstring promises it cannot touch either. Nothing in this repository reaches it — ``bench()``
        # only calls ``panel_boot(database=copy_db)`` and only when the copy has bytes — so the honest
        # fix is to refuse rather than to guess a safer live path.
        return {
            "boot_seconds": None,
            "error": "refused: panel_boot needs a sandbox database copy to run against",
            "request_ms_median": None,
            "request_ms_slowest": None,
            "port": port,
        }

    env_root = database.parent
    os.environ["LEXBRIEF_DATA_ROOT"] = str(env_root)
    os.environ["LEXBRIEF_DB_FILE"] = str(database)
    os.environ["LEXBRIEF_ADMIN_ROOT"] = str(env_root / "admin")
    os.environ["LEXBRIEF_DEPLOY_MODE"] = "none"
    settings = Settings.from_env()
    if auth.load_credentials(settings) is None:
        (env_root / "admin").mkdir(parents=True, exist_ok=True)
        auth.create_admin(settings, "bench", secrets.token_urlsafe(24))

    started = time.perf_counter()
    # Flask's startup banner is written to stdout by ``click.echo``, and a bench that is being
    # redirected into a file is exactly where that does damage: the first run in which the panel
    # actually started produced output beginning with ``* Serving Flask app 'lexbrief.admin.panel'``,
    # so nothing downstream could parse it. The banner belongs on stderr, where Werkzeug already puts
    # its access log.
    with contextlib.redirect_stdout(sys.stderr):
        thread = threading.Thread(target=lambda: serve(settings, port=port), daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}/login"
        first: float | None = None
        detail = ""
        deadline = time.time() + 30.0
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(base, timeout=2) as response:
                    response.read()
                first = time.perf_counter() - started
                break
            except urllib.error.HTTPError as exc:
                exc.read()
                first = time.perf_counter() - started
                break
            except Exception as exc:  # noqa: BLE001 - connection refused until the listener is up
                detail = f"{type(exc).__name__}: {exc}"
                time.sleep(0.05)
    latencies: list[float] = []
    if first is not None:
        for _ in range(10):
            attempt = time.perf_counter()
            try:
                with urllib.request.urlopen(base, timeout=5) as response:
                    response.read()
            except urllib.error.HTTPError as exc:
                exc.read()
            except Exception:  # noqa: BLE001 - a refused request is still a measurement
                pass
            latencies.append(round((time.perf_counter() - attempt) * 1000.0, 1))
    return {
        "boot_seconds": round(first, 3) if first is not None else None,
        "error": detail if first is None else "",
        "request_ms_median": statistics.median(latencies) if latencies else None,
        "request_ms_slowest": max(latencies) if latencies else None,
        "port": port,
    }


def bench(
    settings: Any,
    *,
    repeat: int = 3,
    sandbox: Path | None = None,
    with_panel: bool = True,
) -> dict[str, Any]:
    """Measure the platform's own start costs against a copy of the live database."""
    sandbox = Path(sandbox or PROJECT_ROOT / ".scratch" / "startup-bench")
    copy_db = sandbox / "data" / "lexbrief.db"
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(PROJECT_ROOT),
            "PYTHONIOENCODING": "utf-8",
            "LEXBRIEF_DATA_ROOT": str(sandbox / "data"),
            "LEXBRIEF_DB_FILE": str(copy_db),
            "LEXBRIEF_DEPLOY_MODE": "none",
        }
    )
    python = sys.executable
    report: dict[str, Any] = {
        "measured_at": _stamp(),
        "host": {"total_mb": None, "free_mb_before": _free_mb(), "cpus": os.cpu_count()},
        "copy": {},
        "commands": {},
        "in_process": {},
        "import_breakdown": import_breakdown(),
        "database": {},
        "panel": {},
    }
    from lexbrief.sysinfo import platform_info, system_memory

    report["host"].update(system_memory())
    report["host"].update(platform_info())

    if Path(settings.database_file).exists():
        try:
            report["copy"] = _make_copy(Path(settings.database_file), copy_db)
        except Exception as exc:  # noqa: BLE001 - timing the rest is still worth doing
            report["copy"] = {"error": f"{type(exc).__name__}: {exc}"}

    for label, argv, times in COMMANDS:
        if label.startswith("lexbrief --show-config"):
            # Documented never to create directories or contact Ollama, so it may run on the live
            # root; everything else below is pointed at the sandbox copy.
            local_env = dict(env)
            local_env["LEXBRIEF_DATA_ROOT"] = str(Path(settings.database_file).parent)
            local_env["LEXBRIEF_DB_FILE"] = str(settings.database_file)
        else:
            local_env = env
        report["commands"][label] = _time_command(
            [python, "-X", "utf8", *argv], env=local_env, repeat=min(repeat, times)
        )

    for label, statement in (
        ("import lexbrief", "import lexbrief"),
        ("import lexbrief.admin.panel", "import lexbrief.admin.panel"),
        ("import requests", "import requests"),
        ("import lexbrief.orchestrator", "import lexbrief.orchestrator"),
        ("import bs4", "import bs4"),
    ):
        report["in_process"][label] = in_process_cost(statement)

    if report["copy"].get("bytes"):
        report["database"] = database_cost(copy_db)
        if with_panel:
            report["panel"] = panel_boot(database=copy_db)

    free_after = _free_mb()
    report["host"]["free_mb_after"] = free_after
    report["disk_free_mb"] = round(shutil.disk_usage(str(PROJECT_ROOT)).free / 1048576.0, 1)
    return report


def database_cost(path: Path) -> dict[str, Any]:
    """Connect, warm the schema, run ``quick_check``, count the tables that have rows."""
    from lexbrief.storage.repo import connect

    opens: list[float] = []
    for _ in range(3):
        started = time.perf_counter()
        conn = connect(path)
        conn.execute("SELECT COUNT(*) FROM articles").fetchone()
        conn.close()
        opens.append(round(time.perf_counter() - started, 3))
    conn = connect(path)
    started = time.perf_counter()
    check = conn.execute("PRAGMA quick_check").fetchone()[0]
    quick = round(time.perf_counter() - started, 3)
    counts: dict[str, int] = {}
    for (table,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ):
        try:
            n = int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        except Exception:  # noqa: BLE001 - a virtual table is not worth failing the bench over
            continue
        if n:
            counts[table] = n
    size = Path(path).stat().st_size
    conn.close()
    return {
        "size_mb": round(size / 1048576.0, 2),
        "connect_and_query_seconds": {"fastest": min(opens), "median": statistics.median(opens)},
        "quick_check_seconds": quick,
        "quick_check": check,
        "tables_with_rows": counts,
    }


# ---------------------------------------------------------------------------
# check


def _check_locks(settings: Any) -> list[dict[str, Any]]:
    from lexbrief import locks

    rows: list[dict[str, Any]] = []
    for relative in LOCK_PATHS:
        path = Path(settings.logs_root) / relative
        if not path.exists():
            rows.append(_row("ok", f"lock {path.name}", "free"))
            continue
        holder = locks.read_holder(path)
        if locks.is_stale(path):
            rows.append(
                _row(
                    "warn",
                    f"lock {path.name}",
                    f"held by pid {holder.get('pid', '?')} which is gone or has been recycled; "
                    "the next pass reclaims it with reclaim_stale",
                    action="nothing to do; scripts\\maintenance.cmd explains it in the log",
                )
            )
        else:
            rows.append(
                _row(
                    "ok",
                    f"lock {path.name}",
                    f"held live by pid {holder.get('pid', '?')} since {holder.get('started_at', '?')}",
                )
            )
    return rows


def _check_ram(settings: Any) -> list[dict[str, Any]]:
    from lexbrief.creative.render import _floor

    free = _free_mb()
    floor = _floor(settings)
    if free is None:
        return [_row("warn", "memory", "GlobalMemoryStatusEx unavailable on this host")]
    rows = [
        _row(
            "ok" if free >= floor else "fail",
            "memory for a render",
            f"{free:.0f} MB free against the {floor:.0f} MB browser floor "
            f"({free - floor:+.0f} MB)",
            action="" if free >= floor else "close the browser tabs; the renderer defers below the floor",
        )
    ]
    rows.append(
        _row(
            "ok" if free >= 1200 else "warn",
            "memory for a model load",
            f"{free:.0f} MB free; deepseek-r1 needs roughly 1.6 GB resident and nothing keeps it warm",
        )
    )
    return rows


def _check_provider(settings: Any) -> list[dict[str, Any]]:
    import sqlite3

    path = Path(settings.database_file)
    if not path.exists():
        return [_row("fail", "provider state", f"no database at {path}")]
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT provider_id, state, detail, updated_at, checked_at FROM providers "
                "WHERE capability = 'model' ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return [_row("warn", "provider state", f"could not read: {exc}")]
    if row is None:
        return [_row("warn", "provider state", "no model provider has ever been observed")]
    age_minutes: float | None = None
    try:
        from datetime import datetime, timezone

        stamped = datetime.fromisoformat(str(row["updated_at"]).replace("Z", "+00:00"))
        if stamped.tzinfo is None:
            stamped = stamped.replace(tzinfo=timezone.utc)
        age_minutes = round((datetime.now(timezone.utc) - stamped).total_seconds() / 60.0, 1)
    except (ValueError, TypeError):
        pass
    retry = PROVIDER_RETRY_MINUTES
    state = str(row["state"] or "")
    gated = state in {"TEMPORARILY_UNAVAILABLE", "FREE_BUT_QUEUED", "UNAVAILABLE"}
    verdict = "ok"
    if gated and age_minutes is not None and age_minutes > retry:
        verdict = "warn"
    return [
        _row(
            verdict,
            "provider state",
            f"{state} since {row['updated_at']}"
            + (f" ({age_minutes} min old, retry interval {retry} min)" if age_minutes is not None else ""),
            action=""
            if verdict == "ok"
            else "the latch is past its interval and has not reopened: the next pass should "
            "probe; scripts\\providers.cmd --dry-run --provider ollama then a look at "
            "data\\logs\\ai.log",
        )
    ]


def _check_task(settings: Any) -> list[dict[str, Any]]:
    task = task_registration()
    if not task.get("registered"):
        return [
            _row(
                "fail",
                "scheduled task",
                f"{TASK_NAME} is not registered: {task.get('detail', '')}",
                action="powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\install_journalist_task.ps1",
            )
        ]
    result = task_last_result()
    rows: list[dict[str, Any]] = []
    rows.append(
        _row(
            "ok",
            "scheduled task",
            f"next run {result.get('next_run', '?')}, last run {result.get('last_run', '?')}, "
            f"last result {result.get('last_result_raw', '?')} {result.get('last_result', '')}".strip(),
        )
    )
    if result.get("last_result", "").upper().endswith("C000013A"):
        rows.append(
            _row(
                "warn",
                "last pass ended by an outside event",
                f"{result['last_result']} — {result.get('meaning', '')} "
                f"(at {result.get('last_run', 'unknown time')})",
                action="do not start a second pass by hand; let the schedule run it, the lock is "
                "what keeps one model call at a time true",
            )
        )
        recorded = last_log_line(settings, "journalist", "recorded by the console guard")
        rows.append(
            _row(
                "ok" if recorded else "warn",
                "guard record for that event",
                recorded
                or "journalist.log holds no console-guard line for a terminated pass",
                action=""
                if recorded
                else "that pass ended before the handler existed, or the process was killed "
                "before it could write: the lock goes stale and maintenance reclaims it, and the "
                "runs row goes abandoned at the grace period",
            )
        )
    if task.get("session_bound"):
        rows.append(
            _row(
                "warn",
                "task session binding",
                f"LogonType={task.get('logon_type')}: the pass lives inside the owner's logon "
                "session, so a logoff, a console close or a session disconnect ends it mid-stage",
                action="the runner installs lexbrief.console_guard so the residue is clean and the "
                "cause is on the record; re-registering the task as S4U is the owner's call, "
                "because step 2 of `startup.cmd path` then needs an interactive logon anyway",
            )
        )
    if str(task.get("multiple_instances", "")).lower() != "ignorenew":
        rows.append(
            _row(
                "warn",
                "task overlap policy",
                f"MultipleInstances={task.get('multiple_instances')}",
                action="should be IgnoreNew: two passes means two model calls",
            )
        )
    if str(task.get("disallowed_on_battery", "")) == "True":
        rows.append(
            _row("warn", "battery policy", "the task refuses to start on battery")
        )
    installed = last_log_line(settings, "journalist", "console guard installed")
    rows.append(
        _row(
            "info",
            "last guarded pass",
            installed
            or "no console guard line in the tail of journalist.log — no pass has run since "
            "the handler landed",
        )
    )
    return rows


def _check_boot_links(settings: Any = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    rows.append(
        _row(
            "ok" if OLLAMA_STARTUP_SHORTCUT.exists() else "fail",
            "Ollama autostart",
            str(OLLAMA_STARTUP_SHORTCUT)
            + ("" if OLLAMA_STARTUP_SHORTCUT.exists() else " is missing"),
            action=""
            if OLLAMA_STARTUP_SHORTCUT.exists()
            else "reinstall Ollama, or put the tray app back in the Startup folder; without it "
            "every pass after a reboot finds no provider",
        )
    )
    listing = _run(["tasklist", "/fo", "csv", "/nh"]).lower()
    rows.append(
        _row(
            "ok" if "ollama.exe" in listing else "fail",
            "Ollama running now",
            "ollama.exe is resident"
            if "ollama.exe" in listing
            else "no ollama.exe process",
            action="" if "ollama.exe" in listing else "start Ollama before the next pass",
        )
    )
    warm = model_process(listing)
    rows.append(
        _row(
            "info",
            "model resident",
            f"{warm} is running (model is warm)"
            if warm
            else "no llama-server.exe / ollama_llama_server.exe process — the next call pays "
            "the model load",
        )
    )
    rows.append(
        _row(
            "ok" if os.environ.get("USERNAME") else "warn",
            "interactive session",
            f"running as {os.environ.get('USERNAME', '?')} in session "
            f"{os.environ.get('SESSIONNAME', 'unknown')}",
        )
    )
    return rows


def _check_database(settings: Any) -> list[dict[str, Any]]:
    """Read-only by construction: every open here is ``mode=ro``.

    Integrity is deliberately not tested against the live file. ``PRAGMA quick_check`` runs on a
    read-write open, and closing a read-write connection to a WAL database can checkpoint it — so a
    check command would be a write to the one file the owner cannot afford to have disturbed while a
    pass is in flight. :mod:`lexbrief.restore` does the checked copy against a snapshot instead.
    """
    import sqlite3

    path = Path(settings.database_file)
    if not path.exists():
        return [_row("fail", "database", f"no file at {path}")]
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=3.0)
        try:
            runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return [_row("fail", "database", f"cannot even read it: {exc}")]
    size_mb = round(path.stat().st_size / 1048576.0, 1)
    rows = [
        _row(
            "ok",
            "database readable",
            f"{size_mb} MB, journal_mode={mode}, {runs} run rows recorded",
        )
    ]
    wal = Path(str(path) + "-wal")
    if wal.exists():
        wal_mb = round(wal.stat().st_size / 1048576.0, 1)
        rows.append(
            _row(
                "ok" if wal_mb < 64 else "warn",
                "write-ahead log",
                f"{wal_mb} MB uncheckpointed",
                action=""
                if wal_mb < 64
                else "a long uncheckpointed WAL means a connection is still open — the panel or a "
                "pass is holding it; scripts\\restore.cmd drill reads the last checkpoint",
            )
        )
    return rows


def _check_backups(settings: Any) -> list[dict[str, Any]]:
    root = Path(settings.backups_root)
    if not root.exists():
        return [_row("warn", "backups", f"no backup folder at {root}")]
    copies = sorted(root.glob("*.db"), key=lambda p: p.stat().st_mtime)
    if not copies:
        return [
            _row(
                "warn",
                "backups",
                "the folder is empty",
                action="scripts\\restore.cmd snapshot, or let the next pass take one",
            )
        ]
    newest = copies[-1]
    age_hours = round((time.time() - newest.stat().st_mtime) / 3600.0, 1)
    total_mb = round(sum(p.stat().st_size for p in copies) / 1048576.0, 1)
    return [
        _row(
            "ok" if age_hours <= 26 else "warn",
            "backups",
            f"{len(copies)} copies, {total_mb} MB, newest {age_hours} h old ({newest.name})",
            action="" if age_hours <= 26 else "scripts\\restore.cmd ensure",
        )
    ]


def _check_disk(settings: Any) -> list[dict[str, Any]]:
    free_mb = round(shutil.disk_usage(str(PROJECT_ROOT)).free / 1048576.0, 1)
    return [
        _row(
            "ok" if free_mb > 5000 else "warn",
            "disk",
            f"{free_mb / 1024:.1f} GB free on {PROJECT_ROOT.drive}",
            action="" if free_mb > 5000 else "the backup folder alone is ~35 MB a copy; retention "
            "caps it, but a full volume stops every write",
        )
    ]


def _check_guard(settings: Any) -> list[dict[str, Any]]:
    from lexbrief.console_guard import describe, install

    guard, status = install(None, locks=[], run_id="")
    guard.uninstall()
    return [
        _row(
            "ok" if status.get("installed") else "info",
            "console guard",
            describe(status)
            + (
                f"; console window {status.get('console_window', 'unknown')}"
                if status.get("platform") == "nt"
                else ""
            ),
            action=""
            if status.get("installed")
            else "a pass started from a window keeps its current behaviour: Python unwinds on "
            "Ctrl+C and the orchestrator releases its locks",
        )
    ]


def _check_config(settings: Any) -> list[dict[str, Any]]:
    rows = [
        _row(
            "ok" if Path(sys.executable).name.lower().startswith("python") else "warn",
            "interpreter",
            f"{sys.version.split()[0]} at {sys.executable}",
        )
    ]
    venv_python = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    rows.append(
        _row(
            "ok" if venv_python.exists() else "fail",
            "venv",
            str(venv_python) if venv_python.exists() else f"missing: {venv_python}",
            action=""
            if venv_python.exists()
            else "python -m venv .venv; .venv\\Scripts\\python.exe -m pip install -r requirements.txt",
        )
    )
    return rows


def check(settings: Any, *, include: Iterable[str] | None = None) -> dict[str, Any]:
    """Readiness of the boot path and the next pass. Writes nothing, calls no model."""
    sections: dict[str, Callable[[Any], list[dict[str, Any]]]] = {
        "interpreter": _check_config,
        "database": _check_database,
        "locks": _check_locks,
        "memory": _check_ram,
        "provider": _check_provider,
        "task": _check_task,
        "boot": _check_boot_links,
        "backups": _check_backups,
        "disk": _check_disk,
        "guard": _check_guard,
    }
    wanted = list(include or sections)
    rows: list[dict[str, Any]] = []
    for name in wanted:
        function = sections.get(name)
        if function is None:
            rows.append(_row("warn", name, f"no such check (known: {', '.join(sections)})"))
            continue
        try:
            rows.extend(function(settings))
        except Exception as exc:  # noqa: BLE001 - one bad check must not hide the others
            rows.append(_row("warn", name, f"{type(exc).__name__}: {exc}"))
    return {
        "checked_at": _stamp(),
        "verdict": _worst(rows),
        "counts": {
            grade: sum(1 for row in rows if row["verdict"] == grade)
            for grade in ("ok", "info", "warn", "fail")
        },
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# reporting


def render_check(report: dict[str, Any]) -> str:
    order = {"fail": 0, "warn": 1, "info": 2, "ok": 3}
    rows = sorted(report["rows"], key=lambda row: (order.get(row["verdict"], 4), row["name"]))
    lines = [
        f"LexBrief boot check {report['checked_at']} — {report['verdict'].upper()} "
        f"({report['counts']['fail']} fail, {report['counts']['warn']} warn, "
        f"{report['counts']['ok']} ok)"
    ]
    for row in rows:
        lines.append(f"  {row['verdict'].upper():5s}  {row['name']:34s}  {row['detail']}")
        if row.get("action"):
            lines.append(f"          -> {row['action']}")
    return "\n".join(lines)


def render_bench(report: dict[str, Any]) -> str:
    host = report["host"]
    machine = str(host.get("hostname", "?"))
    if host.get("machine"):
        machine += f" ({host['machine']})"
    lines = [
        f"LexBrief boot bench {report['measured_at']} on {machine} — "
        f"{host.get('total_mb')} MB total, {host.get('free_mb_before')} MB free before, "
        f"{host.get('free_mb_after')} MB after, {report['disk_free_mb']} MB disk free",
    ]
    if report["copy"].get("bytes"):
        lines.append(
            f"  copy taken through the backup API: {report['copy']['seconds']} s for "
            f"{round(report['copy']['bytes'] / 1048576.0, 1)} MB"
        )
    lines.append("  cold starts (fastest / median / slowest, median free-MB drop):")
    for label, row in report["commands"].items():
        lines.append(
            f"    {label:34s} {row['seconds_fastest']:6.2f} / {row['seconds_median']:6.2f} / "
            f"{row['seconds_slowest']:6.2f} s  -{row['free_mb_dropped_median']} MB  "
            f"rc={','.join(str(c) for c in row['exit_codes'])}"
        )
    lines.append("  what each import costs inside one process:")
    for label, row in report["in_process"].items():
        if "error" in row:
            lines.append(f"    {label:34s} {row['error']}")
            continue
        lines.append(
            f"    {label:34s} {row['seconds']:6.2f} s  free {row['free_mb_before']} -> "
            f"{row['free_mb_after']} MB  working set {row['working_set_mb']} MB "
            f"(+{row['working_set_grew_mb']} MB)"
        )
    if report["import_breakdown"]:
        lines.append("  where the import time goes (-X importtime, cumulative):")
        for row in report["import_breakdown"][:8]:
            lines.append(f"    {row['module']:38s} {row['cumulative_ms']:8.1f} ms")
    database = report["database"]
    if database:
        opens = database["connect_and_query_seconds"]
        lines.append(
            f"  database: {database['size_mb']} MB, connect+query {opens['fastest']} s "
            f"(median {opens['median']}), quick_check {database['quick_check_seconds']} s "
            f"({database['quick_check']}), {len(database['tables_with_rows'])} tables with rows"
        )
    panel = report["panel"]
    if panel.get("boot_seconds"):
        lines.append(
            f"  panel: {panel['boot_seconds']} s process-start to first byte on /login "
            f"(port {panel['port']}), then median {panel['request_ms_median']} ms / "
            f"slowest {panel['request_ms_slowest']} ms per request"
        )
    elif panel:
        lines.append(f"  panel: did not answer — {panel.get('error', 'unknown')}")
    return "\n".join(lines)


def render_path() -> str:
    lines = [f"The LexBrief boot path, as it is registered on this machine ({TASK_NAME}):"]
    for link in boot_inventory():
        lines.append(f"  {link['step']}. {link['link']}  [{link['state']}]")
        lines.append(f"     needs: {link['depends_on']}")
        lines.append(f"     see:   {link['how_to_see']}")
    task = task_registration()
    result = task_last_result()
    if task.get("registered"):
        lines.append(
            f"  task: LogonType={task.get('logon_type')} RunLevel={task.get('run_level')} "
            f"overlap={task.get('multiple_instances')} limit={task.get('execution_time_limit')}"
        )
        lines.append(f"        action: {task.get('command')} {task.get('arguments')}")
        lines.append(
            f"        last run {result.get('last_run')} result {result.get('last_result_raw')} "
            f"({result.get('last_result')}); next run {result.get('next_run')}"
        )
        if task.get("session_bound"):
            lines.append(
                "        this task ends when the owner's session ends. That is the exposure "
                "measured on 2026-12-12: passes died mid-stage with 0xC000013A. RUNBOOK §6.1 "
                "counts them and records what each one left behind."
            )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-startup",
        description="Boot-path readiness and cold-start cost for the 8 GB target.",
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    check_parser = sub.add_parser("check", help="can the next pass run? writes nothing")
    check_parser.add_argument("--only", help="comma-separated subset of the checks")
    check_parser.add_argument("--json", action="store_true", help="machine-readable report")
    bench_parser = sub.add_parser("bench", help="measure cold starts against a copy of the database")
    bench_parser.add_argument("--repeat", type=int, default=3)
    bench_parser.add_argument("--no-panel", action="store_true", help="skip the panel boot")
    bench_parser.add_argument("--json", action="store_true", help="dump the whole report")
    sub.add_parser("path", help="print the boot chain in order, with what each link needs")
    return parser


def main(argv: list[str] | None = None) -> int:
    from lexbrief.config import Settings

    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.verb == "check":
        include = [name.strip() for name in args.only.split(",")] if args.only else None
        report = check(settings, include=include)
        print(json.dumps(report, indent=2) if args.json else render_check(report))
        return EXIT_OK if report["verdict"] in {"ok", "info"} else EXIT_ATTENTION
    if args.verb == "bench":
        report = bench(
            settings,
            repeat=max(1, args.repeat),
            with_panel=not args.no_panel,
        )
        print(json.dumps(report, indent=2) if args.json else render_bench(report))
        return EXIT_OK
    if args.verb == "path":
        print(render_path())
        return EXIT_OK
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
