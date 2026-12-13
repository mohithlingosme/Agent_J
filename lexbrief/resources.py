"""Owner-controlled lean mode and a read-only laptop memory report.

Lean mode is one persisted flag that pauses the hourly migration selector.
It exists because this host has 8 GB of RAM shared with the model server and
the owner needs a way to stop optional background work without unregistering
a Windows task or editing scripts. It does not stop the 2-hourly journalist
pass, does not unload a model by itself, and does not touch any process
outside the allow-listed browsers below.

State lives in ``<data_root>/lean.json`` and is written atomically:

    {"enabled": true, "since": "2026-12-13T16:20:00+05:30", "reason": "..."}

The environment variable ``LEXBRIEF_LEAN=1`` forces lean mode on and
``LEXBRIEF_LEAN=0`` forces it off; this is what the tests use, so the real
state file is never rewritten by a test run.

The laptop report reads ``tasklist`` for per-image memory and the registry
Run keys for startup entries. Both are read-only. ``close`` refuses every
image that is not a named browser — it can never touch Qoder, Defender,
Ollama, Python or a Windows process.
"""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ENV_NAME = "LEXBRIEF_LEAN"
STATE_FILE = "lean.json"
MAX_REASON = 200

# The only images `close` will ever target. Everything else is refused.
BROWSERS = {
    "msedge",
    "chrome",
    "firefox",
    "brave",
    "opera",
    "vivaldi",
}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _clean_reason(reason: str) -> str:
    text = " ".join(str(reason or "").split())
    return text[:MAX_REASON]


def state_path(settings) -> Path:
    return Path(settings.data_root) / STATE_FILE


def _env_override() -> bool | None:
    raw = os.environ.get(ENV_NAME, "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return None


def lean_state(settings) -> dict:
    """Return {enabled, since, reason, source}. Never raises."""
    forced = _env_override()
    if forced is not None:
        return {
            "enabled": forced,
            "since": "",
            "reason": f"{ENV_NAME} override",
            "source": "environment",
        }
    path = state_path(settings)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": False, "since": "", "reason": "", "source": "absent"}
    except (OSError, ValueError) as exc:
        return {
            "enabled": False,
            "since": "",
            "reason": f"unreadable state: {exc}",
            "source": "unreadable",
        }
    return {
        "enabled": bool(data.get("enabled")),
        "since": str(data.get("since") or ""),
        "reason": str(data.get("reason") or ""),
        "source": "file",
    }


def is_lean(settings) -> bool:
    return bool(lean_state(settings)["enabled"])


def set_lean(settings, enabled: bool, reason: str = "") -> dict:
    """Persist the flag atomically and return the new state."""
    path = state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "enabled": bool(enabled),
        "since": _now() if enabled else "",
        "reason": _clean_reason(reason) if enabled else "",
    }
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(temporary, path)
    return lean_state(settings)


def parse_tasklist(text: str) -> dict[str, dict]:
    """Aggregate ``tasklist /FO CSV /NH`` rows by image name.

    Returns {image: {processes, memory_mb}}. Memory is what tasklist
    reports (working set); it is a ranking, not a billing figure.
    """
    totals: dict[str, dict] = {}
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if len(row) < 5:
            continue
        image = row[0].strip()
        if not image or image.upper() == "IMAGE NAME":
            continue
        raw = row[4].strip().replace("\u00a0", " ")
        megabytes = 0.0
        if raw.endswith("K"):
            digits = raw[:-1].replace(",", "").replace(".", "", 1)
            try:
                megabytes = float(digits) / 1024.0
            except ValueError:
                megabytes = 0.0
        bucket = totals.setdefault(image, {"processes": 0, "memory_mb": 0.0})
        bucket["processes"] += 1
        bucket["memory_mb"] += megabytes
    return totals


def app_report() -> list[dict]:
    """Every image tasklist can see, largest first, with a closable flag."""
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=20,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [{"image": f"<tasklist failed: {exc}>", "processes": 0, "memory_mb": 0.0, "closable": False}]
    rows = []
    for image, bucket in parse_tasklist(proc.stdout).items():
        name = image[:-4] if image.lower().endswith(".exe") else image
        rows.append(
            {
                "image": image,
                "processes": bucket["processes"],
                "memory_mb": round(bucket["memory_mb"], 1),
                "closable": name.lower() in BROWSERS,
            }
        )
    rows.sort(key=lambda r: r["memory_mb"], reverse=True)
    return rows


def close_app(name: str, yes: bool = False, force: bool = False) -> dict:
    """Close a named browser, or explain what would happen.

    Refuses every name outside BROWSERS before running anything. Without
    ``yes`` it only reports. ``force`` adds taskkill /F /T, which can lose
    unsaved work — the caller has to ask for it explicitly.
    """
    key = str(name or "").strip().lower()
    if key.endswith(".exe"):
        key = key[:-4]
    if key not in BROWSERS:
        allowed = ", ".join(sorted(BROWSERS))
        return {
            "ok": False,
            "image": key,
            "message": f"refusing: only these browsers are closable ({allowed}); no other process is touched",
            "closed": 0,
            "remaining": 0,
        }
    image = f"{key}.exe"
    before = parse_tasklist(_tasklist_text()).get(image, {"processes": 0, "memory_mb": 0.0})
    if before["processes"] == 0:
        return {
            "ok": True,
            "image": image,
            "message": "not running; nothing to close",
            "closed": 0,
            "remaining": 0,
        }
    if not yes:
        return {
            "ok": True,
            "image": image,
            "message": (
                f"would close {before['processes']} process(es) of {image} "
                f"({before['memory_mb']:.0f} MB); re-run with --yes to do it"
            ),
            "closed": 0,
            "remaining": before["processes"],
        }
    command = ["taskkill", "/IM", image]
    if force:
        command += ["/F", "/T"]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=20)
        output = (proc.stdout or "") + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "ok": False,
            "image": image,
            "message": f"taskkill failed: {exc}",
            "closed": 0,
            "remaining": before["processes"],
        }
    after = parse_tasklist(_tasklist_text()).get(image, {"processes": 0, "memory_mb": 0.0})
    closed = max(0, before["processes"] - after["processes"])
    return {
        "ok": True,
        "image": image,
        "message": f"closed {closed} of {before['processes']} process(es); {after['processes']} remain. {output.strip()[:300]}",
        "closed": closed,
        "remaining": after["processes"],
    }


def _tasklist_text() -> str:
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=20,
            encoding="utf-8",
            errors="replace",
        )
        return proc.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def startup_items() -> list[dict]:
    """Read the HKCU and HKLM Run keys. Read-only; nothing is disabled."""
    try:
        import winreg
    except ImportError:
        return []
    locations = [
        ("current user", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("all users", winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ]
    items: list[dict] = []
    for label, root, subkey in locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                index = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    items.append({"scope": label, "name": name, "command": str(value)})
                    index += 1
        except OSError:
            continue
    return sorted(items, key=lambda i: (i["name"].lower(), i["scope"]))


def resident_models() -> list[str]:
    """Raw lines of ``ollama ps`` after its header; empty when none."""
    try:
        proc = subprocess.run(
            ["ollama", "ps"],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return []
    lines = [line.rstrip() for line in (proc.stdout or "").splitlines()]
    return [line for line in lines[1:] if line.strip()]


def free_memory_mb() -> int:
    try:
        from lexbrief import sysinfo

        return int(sysinfo.system_memory().get("available_mb", 0))
    except Exception:
        return 0


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - exercised through scripts/resources.py
    print("use scripts\\resources.cmd for the command-line interface", file=sys.stderr)
    return 2
