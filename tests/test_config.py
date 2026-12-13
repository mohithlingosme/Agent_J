"""Offline tests for the centralized configuration."""

from __future__ import annotations

import json

from lexbrief.config import (
    DEFAULT_MAX_CTX,
    DOMAINS,
    MODEL,
    PROJECT_ROOT,
    Settings,
)


def test_defaults_are_safe_for_the_8gb_target():
    settings = Settings.from_env()

    assert settings.model == MODEL == "deepseek-r1:latest"
    assert settings.max_concurrent_jobs == 1
    assert settings.ollama_max_ctx == DEFAULT_MAX_CTX <= 4096
    assert settings.ollama_max_predict_extraction < settings.ollama_max_predict_brief
    assert settings.domains == DOMAINS


def test_default_paths_live_under_the_data_root():
    settings = Settings.from_env()

    for path in (
        settings.raw_root,
        settings.database_file,
        settings.logs_root,
        settings.reports_root,
        settings.exports_root,
    ):
        assert path.is_relative_to(settings.data_root)


def test_environment_overrides_are_applied(monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", "alt-data")
    monkeypatch.setenv("OLLAMA_MAX_CTX", "4096")
    monkeypatch.setenv("LEXBRIEF_MAX_ITEMS_PER_SOURCE", "7")

    settings = Settings.from_env()

    assert settings.data_root == (PROJECT_ROOT / "alt-data").resolve()
    assert settings.raw_root == settings.data_root / "raw"
    assert settings.ollama_max_ctx == 4096
    assert settings.max_items_per_source == 7


def test_absolute_environment_path_is_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "custom.db"))

    assert Settings.from_env().database_file == (tmp_path / "custom.db").resolve()


def test_invalid_integer_falls_back_and_is_reported(monkeypatch, capsys):
    monkeypatch.setenv("OLLAMA_MAX_CTX", "not-a-number")

    settings = Settings.from_env()

    assert settings.ollama_max_ctx == DEFAULT_MAX_CTX
    assert "OLLAMA_MAX_CTX" in capsys.readouterr().err


def test_out_of_range_value_falls_back(monkeypatch, capsys):
    monkeypatch.setenv("OLLAMA_MAX_CTX", "1")

    settings = Settings.from_env()

    assert settings.ollama_max_ctx == DEFAULT_MAX_CTX
    assert "OLLAMA_MAX_CTX" in capsys.readouterr().err


def test_model_and_job_limit_cannot_be_overridden(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "llama3:latest")
    monkeypatch.setenv("LEXBRIEF_MAX_CONCURRENT_JOBS", "8")

    settings = Settings.from_env()

    assert settings.model == "deepseek-r1:latest"
    assert settings.max_concurrent_jobs == 1


def test_relative_ollama_url_gets_a_trailing_slash_removed(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/")

    assert Settings.from_env().ollama_base_url == "http://127.0.0.1:11434"


def test_as_dict_is_json_serializable():
    payload = json.loads(json.dumps(Settings.from_env().as_dict()))

    assert payload["model"] == "deepseek-r1:latest"
    assert payload["max_concurrent_jobs"] == 1
    assert payload["domains"] == list(DOMAINS)


def test_settings_construction_creates_no_directories(monkeypatch, tmp_path):
    missing = tmp_path / "does-not-exist"
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(missing))

    settings = Settings.from_env()

    assert settings.data_root == missing
    assert not missing.exists()
