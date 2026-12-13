"""The last place a stored brief id can still be data instead of a command.

``approve_brief`` hands the ``brief_id`` column to :func:`lexbrief.deploy.run_deploy`, and the
``git`` preset interpolates it into a string executed with ``shell=True``. Nothing on the
normal path can put a metacharacter in that column -- this platform mints ``brf_<12 hex>``
in :mod:`lexbrief.ai.generator` -- which is exactly why the check belongs here rather than at
some form: a hand-edited row, or a database restored from a backup taken before the id scheme
existed, arrives at the shell with no web request involved at all.
"""

from __future__ import annotations

import pytest

from lexbrief import deploy
from lexbrief.config import Settings

HOSTILE = [
    'brf_1"; calc',
    "brf_1 && del /q data",
    "brf_1 | whoami",
    "brf_1\nwhoami",
    "brf_1$(whoami)",
    "brf_1`id`",
    "brf_1; #",
    "../../Windows/win.ini",
    'brf_1" or "1"="1',
    "brf_1\x00",
]


def _settings(monkeypatch, tmp_path, *, mode: str = "git", command: str = "") -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", mode)
    monkeypatch.setenv("LEXBRIEF_DEPLOY_COMMAND", command)
    return Settings.from_env()


def test_the_pattern_admits_only_a_plain_token():
    for value in ["brf_0a1b2c3d4e5f", "v1.2", "a-b_c", "0"]:
        assert deploy.SAFE_BRIEF_ID.match(value) is not None, value
    for value in ["", "a b", "a/b", "a\\b", "a;b", "a&b", "a\n", "é", "a$ b"]:
        assert deploy.SAFE_BRIEF_ID.match(value) is None, value


def test_a_minted_id_reaches_the_command_that_asked_for_it(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    mode, command = deploy.resolve_command(settings, brief_id="brf_0a1b2c3d4e5f")
    assert mode == "git"
    assert "brf_0a1b2c3d4e5f" in command
    assert f'"{deploy.exports_directory(settings)}"' in command


def test_custom_mode_substitutes_both_tokens(monkeypatch, tmp_path):
    settings = _settings(
        monkeypatch,
        tmp_path,
        mode="custom",
        command="publish.cmd {brief_id} {exports}",
    )
    mode, command = deploy.resolve_command(settings, brief_id="brf_1")
    assert mode == "custom"
    assert command == f"publish.cmd brf_1 {deploy.exports_directory(settings)}"


def test_an_absent_id_is_not_a_refusal(monkeypatch, tmp_path):
    """A deploy can be asked for without naming a brief; an empty id is not a hostile one."""
    settings = _settings(monkeypatch, tmp_path, mode="custom", command="publish.cmd")
    assert deploy.resolve_command(settings, brief_id="")[0] == "custom"


@pytest.mark.parametrize("mode", ["git", "netlify", "custom"])
@pytest.mark.parametrize("brief_id", HOSTILE)
def test_no_shell_metacharacter_is_allowed_into_any_command_mode(
    monkeypatch, tmp_path, mode, brief_id
):
    settings = _settings(monkeypatch, tmp_path, mode=mode, command="publish.cmd {brief_id}")
    with pytest.raises(ValueError) as refused:
        deploy.resolve_command(settings, brief_id=brief_id)
    assert "refusing to put brief id" in str(refused.value)


def test_a_non_string_id_is_refused_rather_than_crashing(monkeypatch, tmp_path):
    """The message slices the id, so a value that is not a str must not reach the slice."""
    settings = _settings(monkeypatch, tmp_path)
    with pytest.raises(ValueError) as refused:
        deploy.resolve_command(settings, brief_id=["brf_1; calc"])
    assert "refusing to put brief id" in str(refused.value)


def test_the_id_in_the_refusal_is_cut_short_and_stays_on_one_line(monkeypatch, tmp_path):
    """The message reaches a terminal and an action log; it must not become a banner.

    The id is echoed, so the echo is capped and the newline inside a hostile id has to
    arrive as the two-character escape rather than a line break in the operator's output.
    """
    settings = _settings(monkeypatch, tmp_path)
    with pytest.raises(ValueError) as refused:
        deploy.resolve_command(settings, brief_id="x" * 200 + ' ; calc & echo "y')
    message = str(refused.value)
    assert len(message) < 300
    assert "\n" not in message and "x" * 40 not in message


def test_a_quoted_id_cannot_escape_the_quoting_of_the_commit_message(monkeypatch, tmp_path):
    """The git preset puts the id inside a double-quoted commit message, unescaped."""
    settings = _settings(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        deploy.resolve_command(settings, brief_id='a" && net user pwn /add && "b')


def test_none_mode_needs_no_id_because_it_runs_nothing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path, mode="none")
    assert deploy.resolve_command(settings, brief_id='brf_1"; calc') == ("none", "")
    result = deploy.run_deploy(settings, brief_id="brf_1")
    assert result.ok and result.command == "" and result.output == "no deploy configured"


def test_an_unknown_mode_is_still_a_value_error(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path, mode="none")
    with pytest.raises(ValueError):
        deploy.resolve_command(settings, brief_id="brf_1", mode="sftp")


def test_run_deploy_reports_a_refusal_without_ever_spawning_a_shell(monkeypatch, tmp_path):
    calls: list = []
    monkeypatch.setattr(
        deploy.subprocess,
        "run",
        lambda *args, **kwargs: calls.append(args),
    )
    settings = _settings(monkeypatch, tmp_path, mode="custom", command="publish.cmd {brief_id}")
    result = deploy.run_deploy(settings, brief_id='brf_1" & calc & "x')
    assert calls == []
    assert result.ok is False
    assert "refusing to put brief id" in result.error
    assert result.command == "", "the refused command must not be handed on for a log or a retry"
