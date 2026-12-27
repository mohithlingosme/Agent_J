"""Settings service: server-side .env import with masking, unknown-key preservation, honest checks."""

from __future__ import annotations

import os

import pytest
import requests

from lexbrief import privatefile
from lexbrief.config import Settings
from lexbrief.studio import envsettings


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    return Settings.from_env()


SAMPLE_ENV = """# owner comment line
LEXBRIEF_ADMIN_PORT=8790
LEXBRIEF_IG_ACCESS_TOKEN=EAAGm0PX4ZCpsBA1234567890abcdef
UNRELATED_TOOL_VAR=keep-me-verbatim
export LEGACY_STYLE="quoted value"
LEXBRIEF_HTTP_TIMEOUT=30 # inline comment
LEXBRIEF_SITE_NAME=OldName
"""


def test_parse_env_text_handles_comments_quotes_and_export():
    values = envsettings.parse_env_text(SAMPLE_ENV)
    assert values["LEXBRIEF_ADMIN_PORT"] == "8790"
    assert values["UNRELATED_TOOL_VAR"] == "keep-me-verbatim"
    assert values["LEGACY_STYLE"] == "quoted value"
    assert values["LEXBRIEF_HTTP_TIMEOUT"] == "30"
    assert "# owner comment line" not in values


def test_masked_view_masks_secrets_and_ignores_unknown_and_os_environ(monkeypatch, tmp_path):
    path = tmp_path / "studio.env"
    path.write_text(SAMPLE_ENV, encoding="utf-8")
    monkeypatch.setenv("SOME_SHELL_SECRET", "do-not-show-me")
    rows = envsettings.masked_view(path)
    by_key = {row["key"]: row for row in rows}
    assert set(by_key) == set(envsettings.KNOWN_KEYS)
    token = by_key["LEXBRIEF_IG_ACCESS_TOKEN"]
    assert token["secret"] is True
    assert token["present"] is True
    assert "EAAGm0PX4ZCpsBA" not in token["value"]
    assert token["value"].endswith("cdef")
    assert by_key["LEXBRIEF_ADMIN_PORT"]["value"] == "8790"
    assert by_key["LEXBRIEF_IG_USER_ID"]["present"] is False
    flat = repr(rows)
    assert "UNRELATED_TOOL_VAR" not in flat
    assert "do-not-show-me" not in flat
    assert "keep-me-verbatim" not in flat


def test_import_summary_lists_unknown_names_but_never_values(tmp_path):
    path = tmp_path / "studio.env"
    path.write_text(SAMPLE_ENV, encoding="utf-8")
    summary = envsettings.import_summary(path)
    assert summary["exists"] is True
    assert "UNRELATED_TOOL_VAR" in summary["unknown_keys"]
    assert summary["recognised_count"] >= 3
    assert summary["unknown_count"] >= 1
    assert "LEXBRIEF_IG_ACCESS_TOKEN" in summary["secret_keys"]
    flat = repr(summary)
    assert "keep-me-verbatim" not in flat
    assert "EAAGm0PX4ZCpsBA" not in flat
    assert summary["known"]["LEXBRIEF_IG_ACCESS_TOKEN"].endswith("cdef")
    assert summary["known"]["LEXBRIEF_ADMIN_PORT"] == "8790"


def test_update_env_file_preserves_comments_and_unknown_lines(monkeypatch, tmp_path):
    path = tmp_path / "studio.env"
    path.write_text(SAMPLE_ENV, encoding="utf-8")
    result = envsettings.update_env_file(
        path,
        {
            "LEXBRIEF_ADMIN_PORT": "8899",
            "LEXBRIEF_HTTP_TIMEOUT": "45",
            "LEXBRIEF_IG_USER_ID": "17841400000000000",
            "LEXBRIEF_SITE_NAME": "",
        },
    )
    text = path.read_text(encoding="utf-8")
    assert result["changed"] is True
    assert sorted(result["written"]) == [
        "LEXBRIEF_ADMIN_PORT",
        "LEXBRIEF_HTTP_TIMEOUT",
        "LEXBRIEF_IG_USER_ID",
    ]
    # preserved exactly: comments, unknown var, export style, secret value
    assert "# owner comment line" in text
    assert "UNRELATED_TOOL_VAR=keep-me-verbatim" in text
    assert 'export LEGACY_STYLE="quoted value"' in text
    assert "LEXBRIEF_IG_ACCESS_TOKEN=EAAGm0PX4ZCpsBA1234567890abcdef" in text
    assert "LEXBRIEF_ADMIN_PORT=8899" in text
    assert "LEXBRIEF_HTTP_TIMEOUT=45" in text
    assert "LEXBRIEF_IG_USER_ID=17841400000000000" in text
    assert "LEXBRIEF_SITE_NAME=" not in text
    assert "LEXBRIEF_SITE_NAME" in result["removed"]
    assert "# Added from MohithBrief Studio settings" in text
    assert "LEXBRIEF_IG_USER_ID=17841400000000000" in text.split("# Added from MohithBrief Studio settings", 1)[1]
    # a second identical update changes nothing
    again = envsettings.update_env_file(
        path,
        {
            "LEXBRIEF_ADMIN_PORT": "8899",
            "LEXBRIEF_HTTP_TIMEOUT": "45",
            "LEXBRIEF_IG_USER_ID": "17841400000000000",
        },
    )
    assert again["changed"] is False
    if os.name == "nt":
        assert privatefile.is_protected(privatefile.protect(path))


def test_update_env_file_refuses_unknown_keys_before_writing(tmp_path):
    path = tmp_path / "studio.env"
    path.write_text(SAMPLE_ENV, encoding="utf-8")
    with pytest.raises(ValueError):
        envsettings.update_env_file(path, {"LEXBRIEF_ADMIN_PORT": "1", "NOT_A_SETTING": "x"})
    assert path.read_text(encoding="utf-8") == SAMPLE_ENV
    with pytest.raises(ValueError):
        envsettings.update_env_file(path, {"LEXBRIEF_SITE_NAME": "bad\nvalue"})


def test_update_env_file_removes_empty_values_and_creates_a_new_file(tmp_path):
    path = tmp_path / "fresh" / "studio.env"
    result = envsettings.update_env_file(path, {"LEXBRIEF_SITE_NAME": "MohithBrief"})
    assert result["changed"] is True
    assert "LEXBRIEF_SITE_NAME=MohithBrief" in path.read_text(encoding="utf-8")
    result2 = envsettings.update_env_file(path, {"LEXBRIEF_SITE_NAME": ""})
    assert result2["removed"] == ["LEXBRIEF_SITE_NAME"]
    assert "LEXBRIEF_SITE_NAME" not in path.read_text(encoding="utf-8")
    # spaces get quoted so dotenv loaders read one value
    envsettings.update_env_file(path, {"LEXBRIEF_SITE_NAME": "Mohith Brief"})
    assert 'LEXBRIEF_SITE_NAME="Mohith Brief"' in path.read_text(encoding="utf-8")


class _Answer:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def test_connection_checks_use_a_real_probe_and_never_print_secrets(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    path = tmp_path / "studio.env"
    path.write_text(
        "LEXBRIEF_IG_ACCESS_TOKEN=EAAGm0PX4ZCpsBA1234567890abcdef\nLEXBRIEF_IG_USER_ID=178414\n",
        encoding="utf-8",
    )
    seen = {}

    def fake_get(url, timeout=None):
        seen["url"] = url
        seen["timeout"] = timeout
        return _Answer(200, {"models": [{"name": "deepseek-r1:latest"}]})

    monkeypatch.setattr(requests, "get", fake_get)
    checks = envsettings.connection_checks(settings, env_path=path)
    by_class = {c["class"]: c for c in checks}
    assert seen["url"].endswith("/api/tags")
    assert by_class["local_model"]["status"] == "ok"
    assert "1 model" in by_class["local_model"]["detail"]
    assert by_class["storage"]["status"] == "ok"
    assert by_class["instagram"]["status"] == "configured_unverified"
    assert by_class["instagram"]["status"] != "connected"
    assert by_class["youtube"]["status"] == "not_configured"
    assert by_class["publishing"]["status"] == "not_configured"
    assert by_class["analytics"]["status"] == "not_configured"
    flat = repr(checks)
    assert "EAAGm0PX4ZCpsBA" not in flat
    assert "178414" not in flat


def test_connection_checks_report_errors_honestly(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    path = tmp_path / "studio.env"

    def fake_get(url, timeout=None):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(requests, "get", fake_get)
    checks = envsettings.connection_checks(settings, env_path=path)
    by_class = {c["class"]: c for c in checks}
    assert by_class["local_model"]["status"] == "unreachable"

    def fake_error(url, timeout=None):
        return _Answer(500)

    monkeypatch.setattr(requests, "get", fake_error)
    checks = envsettings.connection_checks(settings, env_path=path)
    assert {c["class"]: c for c in checks}["local_model"]["status"] == "error"
