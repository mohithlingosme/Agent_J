"""Read-only Windows power audit for the 8 GB target.

Checks the specific ``powercfg`` values that let a scheduled run survive idle,
lid close, and battery transitions. It never changes a setting; ``apply_power.cmd``
does that and needs an Administrator prompt.

Values are matched by setting GUID (falling back to the ``GUID Alias``), because
some aliases are rejected by ``powercfg`` on some Windows builds and some settings
have no alias at all. The output text of ``powercfg`` is English on the target; on a
localized Windows the parser would need localized labels.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import requests

from lexbrief.config import Settings
from lexbrief.sysinfo import platform_info, system_memory, utc_now

GROUP_SLEEP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
GROUP_BUTTONS = "4f971e89-eebd-4455-a8de-9e59040e7347"
GROUP_DISK = "0012ee47-9041-4b5d-9b77-535fba8b1442"
GROUP_USB = "2a737441-1930-4402-8d77-b2bebba308a3"
GROUP_PCIEXPRESS = "501a4d13-42af-4429-9fd1-a8218c268e20"

SETTING_STANDBYIDLE = "29f6c1db-86c6-4292-9c28-d8b36df39334"
SETTING_HIBERNATEIDLE = "9d7815a6-7ee4-497e-8888-515a05f02364"
SETTING_HYBRIDSLEEP = "94d3a615-a899-4ac5-ae2b-e4d8f634367f"
SETTING_RTCWAKE = "bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d"
SETTING_LIDACTION = "5ca83367-6e45-459f-a27b-476b1d01c936"
SETTING_DISKIDLE = "6738e2c4-e8a5-4a42-b16a-e040e769756e"
SETTING_USBSUSPEND = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"
SETTING_ASPM = "ee12f906-d277-404b-b6da-e5fa1a576df5"

# The groups are queried by GUID because some aliases (notably SUB_USB) are not
# accepted by powercfg on every Windows build, and some settings have no alias at
# all. The alias is kept only as the readable half of the key.
DESIRED: dict[tuple[str, str], dict[str, Any]] = {
    ("SUB_SLEEP", "STANDBYIDLE"): {
        "group_guid": GROUP_SLEEP,
        "setting_guid": SETTING_STANDBYIDLE,
        "ac": 0,
        "dc": 0,
        "label": "sleep after (seconds; 0 = never)",
    },
    ("SUB_SLEEP", "HIBERNATEIDLE"): {
        "group_guid": GROUP_SLEEP,
        "setting_guid": SETTING_HIBERNATEIDLE,
        "ac": 0,
        "dc": 0,
        "label": "hibernate after (seconds; 0 = never)",
    },
    ("SUB_SLEEP", "HYBRIDSLEEP"): {
        "group_guid": GROUP_SLEEP,
        "setting_guid": SETTING_HYBRIDSLEEP,
        "ac": 0,
        "dc": 0,
        "label": "hybrid sleep (0 = off)",
    },
    ("SUB_SLEEP", "RTCWAKE"): {
        "group_guid": GROUP_SLEEP,
        "setting_guid": SETTING_RTCWAKE,
        "ac": 1,
        "dc": 1,
        "label": "wake timers (1 = enabled)",
    },
    ("SUB_BUTTONS", "LIDACTION"): {
        "group_guid": GROUP_BUTTONS,
        "setting_guid": SETTING_LIDACTION,
        "ac": 0,
        "dc": 0,
        "label": "lid close action (0 = do nothing)",
    },
    ("SUB_DISK", "DISKIDLE"): {
        "group_guid": GROUP_DISK,
        "setting_guid": SETTING_DISKIDLE,
        "ac": 0,
        "dc": 0,
        "label": "turn off hard disk after (seconds; 0 = never)",
    },
    ("SUB_USB", "USBSELECTIVESUSPEND"): {
        "group_guid": GROUP_USB,
        "setting_guid": SETTING_USBSUSPEND,
        "ac": 0,
        "dc": 0,
        "label": "USB selective suspend (0 = off)",
    },
    ("SUB_PCIEXPRESS", "ASPM"): {
        "group_guid": GROUP_PCIEXPRESS,
        "setting_guid": SETTING_ASPM,
        "ac": 0,
        "dc": 0,
        "label": "PCIe link state power management (0 = off)",
    },
}


def _run_powercfg(*arguments: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["powercfg", *arguments],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("powercfg was not found; this audit requires Windows") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"powercfg timed out: {' '.join(arguments)}") from exc


def parse_settings(output: str) -> dict[str, dict[str, int]]:
    """Map setting GUID and ``GUID Alias`` -> ``{ac, dc}`` from one query block.

    Both keys are recorded: GUIDs are always present, aliases are convenient and
    are missing for some settings (USB selective suspend is one).
    """
    settings: dict[str, dict[str, int]] = {}
    alias: str | None = None
    setting_guid: str | None = None

    def record(key: str | None, field: str, value: int) -> None:
        if key:
            settings.setdefault(key, {})[field] = value

    for line in output.splitlines():
        match = re.match(r"\s*Power Setting GUID:\s*([0-9a-fA-F-]+)", line)
        if match:
            setting_guid = match.group(1).lower()
            alias = None
            settings.setdefault(setting_guid, {})
            continue
        match = re.match(r"\s*GUID Alias:\s*(\S+)", line)
        if match:
            alias = match.group(1)
            settings.setdefault(alias, {})
            continue
        match = re.match(
            r"\s*Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", line
        )
        if match:
            value = int(match.group(1), 16)
            record(setting_guid, "ac", value)
            record(alias, "ac", value)
            continue
        match = re.match(
            r"\s*Current DC Power Setting Index:\s*0x([0-9a-fA-F]+)", line
        )
        if match:
            value = int(match.group(1), 16)
            record(setting_guid, "dc", value)
            record(alias, "dc", value)
    return settings


def read_power_state() -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("the power audit requires Windows")

    scheme = _run_powercfg("/getactivescheme")
    groups: dict[str, dict[str, dict[str, int]]] = {}
    errors: list[str] = []
    for group_guid in sorted(
        {desired["group_guid"] for desired in DESIRED.values()}
    ):
        result = _run_powercfg("/query", "SCHEME_CURRENT", group_guid)
        if result.returncode != 0:
            errors.append(
                f"{group_guid}: "
                f"{result.stderr.strip() or result.stdout.strip() or 'query failed'}"
            )
            continue
        groups[group_guid] = parse_settings(result.stdout)

    sleep_states = _run_powercfg("/a").stdout.strip()
    active_requests = _run_powercfg("/requests").stdout.strip()
    return {
        "active_scheme": scheme.stdout.strip() or scheme.stderr.strip(),
        "groups": groups,
        "sleep_states": sleep_states,
        "active_requests": active_requests,
        "errors": errors,
    }


def evaluate(groups: dict[str, dict[str, dict[str, int]]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for (group, alias), desired in DESIRED.items():
        group_settings = groups.get(desired["group_guid"], {})
        actual = (
            group_settings.get(desired["setting_guid"])
            or group_settings.get(alias)
            or {}
        )
        ac = actual.get("ac")
        dc = actual.get("dc")
        results.append(
            {
                "group": group,
                "group_guid": desired["group_guid"],
                "alias": alias,
                "setting_guid": desired["setting_guid"],
                "label": desired["label"],
                "expected": {"ac": desired["ac"], "dc": desired["dc"]},
                "actual": {"ac": ac, "dc": dc},
                "ok": ac == desired["ac"] and dc == desired["dc"],
            }
        )
    return results


def ollama_status(base_url: str, model: str, timeout: float = 5.0) -> dict[str, Any]:
    status: dict[str, Any] = {
        "base_url": base_url,
        "model": model,
        "reachable": False,
        "model_installed": False,
        "installed_models": [],
        "error": None,
    }
    try:
        response = requests.get(f"{base_url}/api/tags", timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        models = payload.get("models") if isinstance(payload, dict) else None
        installed = []
        for entry in models or []:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("model")
                if isinstance(name, str) and name:
                    installed.append(name)
        status["installed_models"] = installed
        status["reachable"] = True
        status["model_installed"] = model in installed
    except (requests.RequestException, ValueError) as exc:
        status["error"] = str(exc)
    return status


def audit(settings: Settings, *, skip_ollama: bool = False) -> dict[str, Any]:
    state = read_power_state()
    results = evaluate(state["groups"])
    ollama = None if skip_ollama else ollama_status(
        settings.ollama_base_url, settings.model
    )
    power_ok = all(result["ok"] for result in results)
    ollama_ok = (
        True
        if ollama is None
        else bool(ollama["reachable"] and ollama["model_installed"])
    )
    return {
        "generated_at": utc_now(),
        "host": platform_info(),
        "memory": system_memory(),
        "active_scheme": state["active_scheme"],
        "settings": results,
        "power_ok": power_ok,
        "sleep_states": state["sleep_states"],
        "active_requests": state["active_requests"],
        "ollama": ollama,
        "ollama_ok": ollama_ok,
        "all_ok": power_ok and ollama_ok,
        "errors": state["errors"],
    }


def _format_mb(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{value / 1024:.1f} GB"


def print_report(report: dict[str, Any]) -> None:
    memory = report["memory"]
    print(f"LexBrief power audit - {report['generated_at']}")
    print(
        f"Host: {report['host']['hostname']} "
        f"({report['host']['system']} {report['host']['release']}, "
        f"{report['host']['processor'] or 'unknown CPU'})"
    )
    print(f"Memory: {_format_mb(memory.get('total_mb'))} total, "
          f"{_format_mb(memory.get('available_mb'))} available")
    print(f"Active scheme: {report['active_scheme']}")
    print()

    for result in report["settings"]:
        actual = result["actual"]
        expected = result["expected"]
        state = "PASS" if result["ok"] else "FAIL"
        print(
            f"{state}  {result['group']}/{result['alias']:<24} "
            f"AC={actual['ac']} DC={actual['dc']} "
            f"(want AC={expected['ac']} DC={expected['dc']})  {result['label']}"
        )

    print("\nSleep states:")
    for line in report["sleep_states"].splitlines():
        if line.strip():
            print(f"  {line.strip()}")

    print("\nActive power requests:")
    request_lines = [line for line in report["active_requests"].splitlines() if line.strip()]
    if request_lines:
        for line in request_lines:
            print(f"  {line.strip()}")
    else:
        print("  (none)")

    if report["ollama"] is not None:
        ollama = report["ollama"]
        print(
            f"\nOllama: reachable={ollama['reachable']} "
            f"model_installed={ollama['model_installed']} "
            f"({ollama['model']})"
        )
        if ollama["installed_models"]:
            print(f"  installed: {', '.join(ollama['installed_models'])}")
        if ollama["error"]:
            print(f"  error: {ollama['error']}")

    passed = sum(1 for result in report["settings"] if result["ok"])
    print(
        f"\nPower checks: {passed}/{len(report['settings'])} pass; "
        f"Ollama: {'ok' if report['ollama_ok'] else 'not ready'}"
    )
    if report["errors"]:
        print("Query errors:")
        for error in report["errors"]:
            print(f"  {error}")
    print(f"Result: {'PASS' if report['all_ok'] else 'ATTENTION NEEDED'}")


def build_parser() -> argparse.ArgumentParser:
    settings = Settings.from_env()
    parser = argparse.ArgumentParser(
        description="Read-only audit of Windows power settings needed for unattended runs.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    parser.add_argument(
        "--skip-ollama",
        action="store_true",
        help="Audit power settings only; do not contact Ollama.",
    )
    parser.add_argument(
        "--out", default=None, help="Also write the JSON report to this path."
    )
    parser.add_argument("--base-url", default=settings.ollama_base_url)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    settings_for_audit = (
        replace(settings, ollama_base_url=args.base_url)
        if args.base_url != settings.ollama_base_url
        else settings
    )

    try:
        report = audit(settings_for_audit, skip_ollama=args.skip_ollama)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.out:
        output = Path(args.out).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.json:
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print_report(report)

    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
