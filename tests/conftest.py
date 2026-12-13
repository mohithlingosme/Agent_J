"""Shared fixtures: every test starts with no LexBrief or Ollama env overrides."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def clean_lexbrief_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("LEXBRIEF_", "OLLAMA_")):
            monkeypatch.delenv(name, raising=False)
