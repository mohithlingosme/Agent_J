"""Tests for the command line entry point, including the real ``python -m lexbrief`` path."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from lexbrief import __version__
from lexbrief.cli import main
from lexbrief.config import PROJECT_ROOT


def _subprocess_env() -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("LEXBRIEF_", "OLLAMA_"))
    }
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def test_version_flag_in_process(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])

    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_show_config_prints_json(capsys, monkeypatch):
    monkeypatch.setenv("OLLAMA_MAX_CTX", "4096")

    assert main(["--show-config"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["model"] == "deepseek-r1:latest"
    assert payload["max_concurrent_jobs"] == 1
    assert payload["ollama_max_ctx"] == 4096


def test_no_arguments_prints_help(capsys):
    assert main([]) == 0
    assert "usage: lexbrief" in capsys.readouterr().out


def test_module_entry_point_works():
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "lexbrief", "--version"],
        cwd=PROJECT_ROOT,
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    assert f"lexbrief {__version__}" in completed.stdout


def test_show_config_survives_the_module_entry_point():
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "lexbrief", "--show-config"],
        cwd=PROJECT_ROOT,
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["project_root"] == str(PROJECT_ROOT)
    assert payload["database_file"].endswith("lexbrief.db")
