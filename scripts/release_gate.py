#!/usr/bin/env python
"""MB9-05: release gate — the full test suite on this host, measured and recorded.

Run from the project root:

    python scripts/release_gate.py
    python scripts/release_gate.py --out <directory>

What it does, without estimating anything:

* records the host (platform, Python, CPU count, physical memory before and after)
  and the working tree state (HEAD, how many files are modified/untracked) so a
  reader can see whether the machine was idle and what was under test;
* runs the complete pytest suite once as a child process with the project's own
  configuration (`-o addopts=""`, `-q`, `-rs`), capturing the full output to
  `gate_pytest.log` in the output folder;
* parses the summary counts and the skipped-test list from that output;
* fails the gate when any test fails or errors, when the run is missing a
  collected test, when any gate-critical test file (the Studio, security,
  migration, restore, orchestrator and evaluation suites) is skipped, or when
  the rollback path is missing from the RUNBOOK.

Writes ``release_gate_evidence.json`` and ``release_gate_evidence.md`` to
``--out`` (default ``reports/gate``). Exit code 0 only when every check passed.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

#: Test files whose tests the gate refuses to see skipped or failed.
CRITICAL_GLOBS = (
    "tests/test_studio_*.py",
    "tests/test_phase9_*.py",
    "tests/test_migrations_v7.py",
    "tests/test_migrations_v8.py",
    "tests/test_migrations_v9.py",
    "tests/test_migrations_v10.py",
    "tests/test_migrations_v11.py",
    "tests/test_migrations_v12.py",
    "tests/test_migrations_v13.py",
    "tests/test_migrations_v14.py",
    "tests/test_migrations_v15.py",
    "tests/test_migrations_v16.py",
    "tests/test_migrations_v17.py",
    "tests/test_r2_*.py",
    "tests/test_r3_*.py",
    "tests/test_r4_*.py",
    "tests/test_r5_*.py",
    "tests/test_r6_*.py",
    "tests/test_r7_*.py",
    "tests/test_r8_*.py",
    "tests/test_r9_*.py",
    "tests/test_r10_*.py",
    "tests/test_r11_*.py",
    "tests/test_secret_scan.py",
    "tests/test_admin_auth.py",
    "tests/test_admin_panel.py",
    "tests/test_admin_studio.py",
    "tests/test_budget.py",
    "tests/test_policy.py",
    "tests/test_restore.py",
    "tests/test_restore_cli.py",
    "tests/test_orchestrator.py",
    "tests/test_evaluation.py",
)

#: Skips in gate-critical files that are deliberate platform guards, not gaps.
#: Each entry names the file, the exact skip reason pytest prints, and why it
#: cannot run on this host. Anything else skipped in a critical file fails the gate.
CRITICAL_SKIP_ALLOWLIST = (
    {
        "file": "tests/test_studio_secrets.py",
        "reason": "the non-Windows refusal is what is under test here",
        "why": "the test asserts that the vault refuses on non-Windows; the Windows path "
        "(DPAPI read/write, rotation, revocation) runs and passes in the same file",
    },
)


def _skip_is_allowed(line: str) -> bool:
    return any(
        item["file"] in line.replace("\\", "/") and item["reason"] in line
        for item in CRITICAL_SKIP_ALLOWLIST
    )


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


def host_memory() -> dict[str, Any]:
    """Physical memory in MB as Windows reports it, or an honest absence."""
    try:
        status = _MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {"available": False, "note": "GlobalMemoryStatusEx returned 0"}
        return {
            "available": True,
            "total_mb": round(status.ullTotalPhys / 1048576, 1),
            "available_mb": round(status.ullAvailPhys / 1048576, 1),
            "load_percent": int(status.dwMemoryLoad),
        }
    except Exception as exc:  # pragma: no cover - non-Windows or restricted
        return {"available": False, "note": type(exc).__name__}


def _git(*args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def repo_state() -> dict[str, Any]:
    head = _git("log", "-1", "--format=%h %s")
    porcelain = _git("status", "--porcelain")
    lines = [line for line in porcelain.splitlines() if line.strip()]
    modified = sum(1 for line in lines if not line.startswith("??"))
    untracked = sum(1 for line in lines if line.startswith("??"))
    return {
        "head": head,
        "modified_or_deleted": modified,
        "untracked": untracked,
        "dirty_entries": len(lines),
    }


def collect_count() -> int:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts="],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"(\d+) tests? collected", result.stdout + result.stderr)
    return int(match.group(1)) if match else 0


_COUNT_RE = re.compile(
    r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|warnings?)\b"
)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 2)


def parse_summary(output: str) -> dict[str, Any]:
    """Pull the counts and the skipped list out of pytest's textual output."""
    counts: dict[str, int] = {}
    summary_line = ""
    for line in reversed(output.splitlines()):
        if (" passed" in line or " failed" in line or " error" in line) and " in " in line:
            summary_line = line.strip()
            for number, label in _COUNT_RE.findall(summary_line):
                key = "error" if label.startswith("error") else label.rstrip("s")
                if label == "passed":
                    key = "passed"
                elif label == "failed":
                    key = "failed"
                elif label == "skipped":
                    key = "skipped"
                counts[key] = counts.get(key, 0) + int(number)
            break
    skipped: list[str] = []
    failed: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("SKIPPED ["):
            skipped.append(stripped)
        elif stripped.startswith("FAILED ") or stripped.startswith("ERROR "):
            if " - " in stripped:
                failed.append(stripped)
    return {"counts": counts, "summary_line": summary_line, "skipped": skipped, "failed": failed}


class _Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, ok: bool, detail: Any = "") -> None:
        self.items.append({"name": name, "ok": bool(ok), "detail": detail})

    @property
    def failed(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item["ok"]]


def _critical_files() -> list[str]:
    found: set[str] = set()
    for pattern in CRITICAL_GLOBS:
        for path in ROOT.glob(pattern):
            found.add(path.relative_to(ROOT).as_posix())
    return sorted(found)


def run_gate(out_dir: Path) -> int:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    checks = _Checks()

    host_before = host_memory()
    repo_before = repo_state()
    critical = _critical_files()
    collected = collect_count()

    log_path = out_dir / "gate_pytest.log"
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-o",
        "addopts=",
        "-q",
        "-rs",
        "--no-header",
    ]
    started_wall = time.perf_counter()
    timed_out = False
    try:
        proc = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3600,
            check=False,
        )
        exit_code = proc.returncode
        output = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -1
        output = (exc.stdout or "") + (exc.stderr or "") if isinstance(exc.stdout, str) else ""
    duration_s = round(time.perf_counter() - started_wall, 2)
    log_path.write_text(output, encoding="utf-8")

    parsed = parse_summary(output)
    counts = parsed["counts"]
    host_after = host_memory()
    repo_after = repo_state()

    checks.add("the suite ran to completion (not timed out)", not timed_out, duration_s)
    checks.add("pytest exited 0", exit_code == 0, exit_code)
    checks.add(
        "no test failed or errored",
        counts.get("failed", 0) == 0 and counts.get("error", 0) == 0,
        {k: counts.get(k, 0) for k in ("failed", "error")},
    )
    checks.add(
        "the number of collected tests is greater than zero",
        collected > 0,
        collected,
    )
    accounted = (
        counts.get("passed", 0)
        + counts.get("failed", 0)
        + counts.get("skipped", 0)
        + counts.get("error", 0)
        + counts.get("xfailed", 0)
        + counts.get("xpassed", 0)
    )
    checks.add(
        "every collected test is accounted for in the summary",
        collected == accounted,
        {"collected": collected, "accounted": accounted},
    )

    critical_skipped = [
        line
        for line in parsed["skipped"]
        if any(Path(name).name in line for name in critical)
    ]
    critical_skipped_unexpected = [
        line for line in critical_skipped if not _skip_is_allowed(line)
    ]
    critical_failed = [
        line
        for line in parsed["failed"]
        if any(Path(name).name in line for name in critical)
    ]
    checks.add(
        "no gate-critical test was skipped without a documented platform exception",
        not critical_skipped_unexpected,
        {
            "skipped": critical_skipped,
            "unexpected": critical_skipped_unexpected,
            "allowlist": [item["file"] for item in CRITICAL_SKIP_ALLOWLIST],
        },
    )
    checks.add(
        "no gate-critical test failed",
        not critical_failed,
        critical_failed,
    )
    checks.add(
        "the gate-critical file list was found",
        len(critical) > 0,
        len(critical),
    )

    runbook = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8", errors="replace")
    checks.add(
        "the rollback path is documented in docs/RUNBOOK.md",
        "**Rollback.**" in runbook and "### 5.17" in runbook,
        {"section_5_17": "### 5.17" in runbook, "rollback_paragraph": "**Rollback.**" in runbook},
    )

    result = "pass" if not checks.failed else "fail"
    evidence: dict[str, Any] = {
        "schema": "mohithbrief-release-gate-v1",
        "mb": "MB9-05",
        "generated_at": generated_at,
        "result": result,
        "checks_passed": len(checks.items) - len(checks.failed),
        "checks_total": len(checks.items),
        "duration_seconds": duration_s,
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "memory_before": host_before,
            "memory_after": host_after,
        },
        "repo": {"before": repo_before, "after": repo_after},
        "command": command,
        "exit_code": exit_code,
        "collected": collected,
        "counts": counts,
        "summary_line": parsed["summary_line"],
        "skipped": parsed["skipped"],
        "failed": parsed["failed"],
        "critical_files": critical,
        "critical_skipped": critical_skipped,
        "critical_skipped_unexpected": critical_skipped_unexpected,
        "critical_skip_allowlist": list(CRITICAL_SKIP_ALLOWLIST),
        "critical_failed": critical_failed,
        "checks": checks.items,
        "pytest_log": str(log_path),
        "pytest_log_bytes": log_path.stat().st_size,
    }
    (out_dir / "release_gate_evidence.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    def mem_text(value: dict[str, Any]) -> str:
        if not value.get("available"):
            return value.get("note", "unavailable")
        return f"{value['available_mb']} MB available of {value['total_mb']} MB ({value['load_percent']}% in use)"

    lines = [
        "# MB9-05 — Release gate: full test suite and recorded evidence",
        "",
        "Generated by `scripts/release_gate.py` from an actual run; every value below was read from that run.",
        "",
        f"- Generated at (UTC): {generated_at}",
        f"- Result: **{result.upper()}** — {evidence['checks_passed']} of {evidence['checks_total']} checks passed",
        f"- Duration: {duration_s} s · pytest exit code: {exit_code} · timed out: {timed_out}",
        f"- Host: {evidence['host']['platform']} · Python {evidence['host']['python']} · {evidence['host']['cpu_count']} logical CPUs",
        f"- Host memory at start: {mem_text(host_before)}; at end: {mem_text(host_after)}",
        f"- Working tree: HEAD `{repo_before['head']}` · {repo_before['dirty_entries']} changed paths "
        f"({repo_before['modified_or_deleted']} modified/deleted, {repo_before['untracked']} untracked) — uncommitted, as the owner commits",
        f"- Command: `{' '.join(Path(part).name if part == sys.executable else part for part in command)}`",
        f"- Full pytest output: `gate_pytest.log` ({evidence['pytest_log_bytes']} bytes) beside this file",
        "",
        "## Test summary",
        "",
        f"Collected: **{collected}** · accounted for: **{accounted}**",
        "",
        "| Outcome | Count |",
        "| --- | --- |",
    ]
    for key in ("passed", "failed", "error", "skipped", "xfailed", "xpassed"):
        lines.append(f"| {key} | {counts.get(key, 0)} |")
    lines += [
        "",
        f"Summary line: `{parsed['summary_line']}`",
        "",
        "## Skipped tests",
        "",
    ]
    if parsed["skipped"]:
        lines += ["| Line |", "| --- |"]
        for line in parsed["skipped"]:
            lines.append("| " + line.replace("|", "\\|") + " |")
    else:
        lines.append("None.")
    lines += [
        "",
        "## Gate-critical test files",
        "",
        f"{len(critical)} files; skipped in this run: **{len(critical_skipped)}** "
        f"(unexpected: **{len(critical_skipped_unexpected)}**), failed: **{len(critical_failed)}**.",
        "",
        "Allowed platform-guard skips:",
        "",
        *[
            f"- `{item['file']}` — reason `{item['reason']}` — {item['why']}"
            for item in CRITICAL_SKIP_ALLOWLIST
        ],
        "",
        "```",
        *critical,
        "```",
        "",
        "## Checks",
        "",
        "| Check | Result | Detail |",
        "| --- | --- | --- |",
    ]
    for item in checks.items:
        detail = item["detail"]
        if isinstance(detail, (dict, list)):
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        detail_text = str(detail).replace("|", "\\|")
        lines.append(f"| {item['name']} | {'pass' if item['ok'] else 'FAIL'} | {detail_text} |")
    lines += [
        "",
        "## Rollback path",
        "",
        "Documented in `docs/RUNBOOK.md` §5.17 (*Rollback*): schema v7–v9 are additive; the",
        "pre-upgrade copy stays in `data\\backups` (14 kept by `backup.py`); to roll back, stop the",
        "panel and the scheduled task, run `scripts\\restore.cmd drill` then `restore --apply`",
        "against `data\\lexbrief.db` (§5.16), and keep the previous code tree. A backup older than",
        "schema v7 loses the Studio tables, which the drill's `absent tables` line reports.",
        "",
        "## What this gate is and is not",
        "",
        "- It is one full-suite run on this machine at the time recorded above; the host memory",
        "  figures at the start and end make a busy machine visible.",
        "- It runs the suite exactly as pytest is configured in the repository (`-o addopts=\"\"`,",
        "  `-q`, `-rs`), as a child process, with the log kept beside this file.",
        "- It does not install anything, change the database, or start the panel; tests use their",
        "  own temporary data roots by convention.",
    ]
    (out_dir / "release_gate_evidence.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"result: {result} ({evidence['checks_passed']}/{evidence['checks_total']} checks) in {duration_s}s")
    print(f"counts: {counts}")
    print(f"wrote {out_dir / 'release_gate_evidence.json'}")
    print(f"wrote {out_dir / 'release_gate_evidence.md'}")
    for item in checks.failed:
        print(f"FAILED CHECK: {item['name']} -> {item['detail']}")
    return 0 if result == "pass" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "reports" / "gate"), help="output directory")
    args = parser.parse_args(argv)
    return run_gate(Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
