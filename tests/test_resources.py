"""Lean mode and the laptop report: a pause that persists, a close that refuses.

The selector pause must survive restarts, must lose to nothing, and must be
visible in `work status`. The close command must be incapable of touching any
process that is not a named browser — proved here by making subprocess.run
explode if a refusal ever reaches it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief import resources

ROOT = Path(__file__).resolve().parents[1]


def settings_for(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(data_root=tmp_path)


def test_absent_state_is_off(tmp_path, monkeypatch):
    monkeypatch.delenv(resources.ENV_NAME, raising=False)
    state = resources.lean_state(settings_for(tmp_path))
    assert state == {"enabled": False, "since": "", "reason": "", "source": "absent"}


def test_roundtrip_persists_and_clears(tmp_path, monkeypatch):
    monkeypatch.delenv(resources.ENV_NAME, raising=False)
    settings = settings_for(tmp_path)
    state = resources.set_lean(settings, True, "golden evaluation\nrunning")
    assert state["enabled"] is True
    assert state["since"]
    assert state["reason"] == "golden evaluation running"
    assert resources.is_lean(settings)
    import json

    stored = json.loads((tmp_path / resources.STATE_FILE).read_text(encoding="utf-8"))
    assert stored["enabled"] is True
    off = resources.set_lean(settings, False)
    assert off["enabled"] is False
    assert off["since"] == ""
    assert not resources.is_lean(settings)


def test_environment_forces_either_way(tmp_path, monkeypatch):
    settings = settings_for(tmp_path)
    resources.set_lean(settings, True, "file says on")
    monkeypatch.setenv(resources.ENV_NAME, "0")
    assert resources.lean_state(settings)["source"] == "environment"
    assert not resources.is_lean(settings)
    monkeypatch.setenv(resources.ENV_NAME, "1")
    assert resources.is_lean(settings)
    assert resources.lean_state(settings)["enabled"] is True


def test_unreadable_state_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.delenv(resources.ENV_NAME, raising=False)
    (tmp_path / resources.STATE_FILE).write_text("{not json", encoding="utf-8")
    state = resources.lean_state(settings_for(tmp_path))
    assert state["enabled"] is False
    assert state["source"] == "unreadable"


def test_parse_tasklist_aggregates_and_reads_memory():
    text = (
        '"msedge.exe","1","Console","1","143,252 K"\n'
        '"msedge.exe","2","Console","1","36,000 K"\n'
        '"ollama.exe","3","Console","1","18,600 K"\n'
        '"python.exe","4","Console","1","900 K"\n'
    )
    totals = resources.parse_tasklist(text)
    assert totals["msedge.exe"]["processes"] == 2
    assert totals["msedge.exe"]["memory_mb"] == pytest.approx(175.05, abs=0.1)
    assert totals["python.exe"]["memory_mb"] == pytest.approx(0.88, abs=0.01)


def test_close_refuses_anything_that_is_not_a_browser(monkeypatch):
    def explode(*args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("subprocess must not run for a refused name")

    monkeypatch.setattr(resources.subprocess, "run", explode)
    for name in ("qoder", "ollama", "python", "winlogon", "svchost", "msmpeng"):
        result = resources.close_app(name, yes=True)
        assert result["ok"] is False
        assert "refusing" in result["message"]


def test_close_without_yes_only_reports(monkeypatch):
    sample = '"msedge.exe","1","Console","1","143,252 K"\n'
    monkeypatch.setattr(resources, "_tasklist_text", lambda: sample)

    def explode(*args, **kwargs):  # pragma: no cover - dry run must not kill
        raise AssertionError("taskkill must not run without --yes")

    monkeypatch.setattr(resources.subprocess, "run", explode)
    result = resources.close_app("msedge")
    assert result["ok"] is True
    assert result["remaining"] == 1
    assert "would close 1 process" in result["message"]


def test_work_tick_pauses_when_lean_is_forced(tmp_path):
    env = dict(os.environ)
    env.update(
        {
            resources.ENV_NAME: "1",
            "LEXBRIEF_DATA_ROOT": str(tmp_path / "data"),
            "LEXBRIEF_DB_FILE": str(tmp_path / "data" / "lexbrief.db"),
        }
    )
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "work.py"), "tick"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "LEAN paused" in proc.stdout
    assert "nothing claimed" in proc.stdout
