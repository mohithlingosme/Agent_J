"""The admin command line's refusals, which are the difference between a repair and a loss.

``data\\admin\\admin.json`` is the only copy of the super-admin id and its TOTP secret on this
machine -- nothing else writes it and no backup contains it, because the backup path is the
database. So every command here that can see an unusable credential file has to say *unusable*
rather than *absent*: the advice that follows "no admin is configured" is ``setup``, and
``setup`` replaces the file.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from lexbrief import admin_cli, privatefile
from lexbrief.admin import auth

BROKEN = '{"admin_id": "editor", "pass'


def _settings(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    return admin_cli.Settings.from_env()


def _damage(settings, body: str):
    path = auth.credentials_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_setup_refuses_to_replace_an_existing_admin(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="SECRET3")
    monkeypatch.setattr(admin_cli, "_prompt_password", lambda: "another correct horse")
    assert admin_cli.main(["setup", "--id", "intruder"]) == admin_cli.EXIT_USAGE
    assert "already exists" in capsys.readouterr().err
    assert auth.load_credentials(settings)["admin_id"] == "editor"


def test_setup_refuses_to_replace_a_damaged_credential_file(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    path = _damage(settings, BROKEN)
    monkeypatch.setattr(admin_cli, "_prompt_password", lambda: "another correct horse")
    assert admin_cli.main(["setup", "--id", "editor"]) == admin_cli.EXIT_USAGE
    err = capsys.readouterr().err
    assert "exists but it is not valid JSON" in err
    assert "authenticator secret" in err
    assert "--force" in err
    assert path.read_text(encoding="utf-8") == BROKEN


def test_setup_force_still_replaces_when_the_owner_insists(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    _damage(settings, "garbage")
    monkeypatch.setattr(admin_cli, "_prompt_password", lambda: "another correct horse")
    code = admin_cli.main(["setup", "--id", "editor", "--no-totp", "--force"])
    assert code == admin_cli.EXIT_OK
    assert auth.load_credentials(settings)["admin_id"] == "editor"
    assert "created at" in capsys.readouterr().out


def test_reset_password_refuses_a_damaged_file_rather_than_rewriting_it(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    path = _damage(settings, BROKEN)
    monkeypatch.setattr(admin_cli, "_prompt_password", lambda: "another correct horse")
    assert admin_cli.main(["reset-password"]) == admin_cli.EXIT_USAGE
    assert "not a password reset" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == BROKEN


def test_status_names_the_clock_and_the_lockout_it_dismissed(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    (settings.admin_root / "login_state.json").write_text(
        json.dumps({"failures": 0, "locked_until": time.time() + 30 * 86400}),
        encoding="utf-8",
    )
    assert admin_cli.main(["status", "--json"]) == admin_cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["locked_for_seconds"] == 0
    assert payload["ignored_lockout_seconds"] > auth.LOCK_CEILING_SECONDS
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", payload["machine_clock_utc"]
    )
    assert payload["credential_problem"] == ""

    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    printed = capsys.readouterr().out
    assert "clock       reads" in printed
    assert "skew        a stored lockout" in printed


def test_status_reports_damage_as_damage_not_as_an_absent_admin(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    _damage(settings, "[]")
    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    printed = capsys.readouterr().out
    assert "exists but it holds a JSON list, not an object" in printed
    assert "setup refused" in printed
    assert "no admin configured" not in printed


def test_serve_refuses_a_damaged_file_before_it_can_lock_the_owner_out(monkeypatch, tmp_path, capsys):
    started: list = []
    monkeypatch.setattr(
        "lexbrief.admin.panel.serve",
        lambda settings, port=None: started.append(port),
    )
    settings = _settings(monkeypatch, tmp_path)
    path = _damage(settings, BROKEN)
    assert admin_cli.main(["serve"]) == admin_cli.EXIT_USAGE
    err = capsys.readouterr().err
    assert "not serving" in err
    assert "no admin configured" not in err
    assert not started
    assert path.read_text(encoding="utf-8") == BROKEN


def test_serve_says_setup_only_when_there_is_really_no_admin(monkeypatch, tmp_path, capsys):
    started: list = []
    monkeypatch.setattr(
        "lexbrief.admin.panel.serve",
        lambda settings, port=None: started.append(port),
    )
    _settings(monkeypatch, tmp_path)
    assert admin_cli.main(["serve"]) == admin_cli.EXIT_USAGE
    assert "no admin configured" in capsys.readouterr().err
    assert not started

    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    assert admin_cli.main(["serve", "--port", "8899"]) == admin_cli.EXIT_OK
    assert started == [8899]


# -- the access control list of the credential files --------------------------


def test_protect_tightens_the_directory_and_every_credential_file(
    monkeypatch, tmp_path, capsys
):
    """The sweep order, and the directory going through the directory rules.

    That second half is the POSIX bug: ``0600`` on a folder keeps others out *and* keeps the
    owner out, because a directory needs the traverse bit to be entered at all. So a folder is
    narrowed by :func:`lexbrief.privatefile.protect_directory` and never by ``protect``.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="SECRET3")
    (settings.admin_root / "login_state.json").write_text('{"failures": 0}', encoding="utf-8")
    # A hand-copied sidecar keeps its own name: protect works out what is there now.
    stray = settings.admin_root / "notes.txt"
    stray.write_text("not a credential file", encoding="utf-8")
    seen: list = []
    real_file, real_directory = privatefile.protect, privatefile.protect_directory

    def record_file(path):
        seen.append(("file", Path(path)))
        return real_file(path)

    def record_directory(path):
        seen.append(("directory", Path(path)))
        return real_directory(path)

    monkeypatch.setattr(privatefile, "protect", record_file)
    monkeypatch.setattr(privatefile, "protect_directory", record_directory)
    assert admin_cli.main(["protect"]) == admin_cli.EXIT_OK
    printed = capsys.readouterr().out
    assert seen == [
        ("directory", Path(settings.admin_root)),
        ("file", Path(settings.admin_root) / "admin.json"),
        ("file", Path(settings.admin_root) / "login_state.json"),
    ], "the folder with its own rules, then its JSON files in order, and nothing else"
    assert "credential directory" in printed
    assert "every credential path is reachable only by this account" in printed
    assert privatefile.is_protected(privatefile.acl_state(auth.credentials_path(settings)))
    assert not any(item.name == "notes.txt" for _, item in seen)


def test_protect_says_absent_rather_than_failing_when_there_is_nothing_to_do(
    monkeypatch, tmp_path, capsys
):
    settings = _settings(monkeypatch, tmp_path)
    assert admin_cli.main(["protect"]) == admin_cli.EXIT_OK
    assert "absent" in capsys.readouterr().out


def test_protect_fails_loudly_when_a_path_stays_reachable_too_broadly(
    monkeypatch, tmp_path, capsys
):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    monkeypatch.setattr(privatefile, "protect", lambda path: "inherited from its directory")
    assert admin_cli.main(["protect"]) == admin_cli.EXIT_FAILED
    printed = capsys.readouterr().out
    assert "still reachable by another principal" in printed
    assert "inherited from its directory" in printed


def test_status_reads_the_access_state_without_touching_it(monkeypatch, tmp_path, capsys):
    """``status`` is what an owner runs in a panic; it must not change an ACL.

    Task #48's diagnosis was a read that quietly rewrote things. Here the read is
    ``icacls`` only, and the repair is a named command the owner presses.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="SECRET3")

    def no_writes(path):
        raise AssertionError(f"status must not tighten anything, and it touched {path}")

    monkeypatch.setattr(privatefile, "protect", no_writes)
    assert admin_cli.main(["status", "--json"]) == admin_cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["credential_access"] == privatefile.acl_state(
        auth.credentials_path(settings)
    )
    assert payload["admin_root_access"] == privatefile.acl_state(settings.admin_root)
    assert payload["parent_access"] == privatefile.acl_state(
        Path(settings.admin_root).parent
    ), "the delete vector is part of the machine-readable answer too"
    assert payload["credentials_parent"] == str(Path(settings.admin_root).parent)
    assert "SECRET3" not in json.dumps(payload)
    assert "password_hash" not in json.dumps(payload)


def test_status_only_suggests_protect_when_there_is_something_to_suggest(
    monkeypatch, tmp_path, capsys
):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    monkeypatch.setattr(privatefile, "acl_state", lambda path: "owner-only")
    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    printed = capsys.readouterr().out
    assert "\naccess      " in printed
    assert "\ndirectory   " in printed, "the folder is part of the answer, not scenery"
    assert "\nparent      " in printed, "the folder above decides whether this one survives"
    assert "admin.cmd protect" not in printed, "a protected path needs no advice"
    assert str(auth.credentials_path(settings)) in printed

    monkeypatch.setattr(privatefile, "acl_state", lambda path: "inherited from its directory")
    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    advice = capsys.readouterr().out
    assert "access      inherited from its directory" in advice
    assert advice.count(r"-- run: scripts\admin.cmd protect") == 3, advice


def test_a_group_writable_credential_directory_is_the_one_things_the_owner_must_see(
    monkeypatch, tmp_path, capsys
):
    """An owner-only file in a directory anyone may write to is a deletable file.

    So the advice has to appear for that case alone as well: the file reads as protected, and
    only the directory line says the path is exposed.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    real_state = privatefile.acl_state

    def state(path):
        if str(path) == str(settings.admin_root):
            return "inherited from its directory"
        if str(path) == str(Path(settings.admin_root).parent):
            return "owner-only"
        return real_state(path)

    monkeypatch.setattr(privatefile, "acl_state", state)
    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    advice = capsys.readouterr().out
    assert "access      owner-only" in advice
    assert "directory   inherited from its directory" in advice
    assert advice.count(r"-- run: scripts\admin.cmd protect") == 1, advice


def test_the_directory_above_is_told_about_separately_because_the_fix_is(
    monkeypatch, tmp_path, capsys
):
    """``protect`` cannot be the advice for a broad ``data``: it would not change it.

    An owner who runs the named command and sees the same line again loses faith in every
    line. So the parent points at ``protect --parent``, and the two verbs are never
    interchangeable in the output.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    real_state = privatefile.acl_state

    def state(path):
        if str(path) == str(Path(settings.admin_root).parent):
            return "inherited from its directory"
        return real_state(path)

    monkeypatch.setattr(privatefile, "acl_state", state)
    assert admin_cli.main(["status"]) == admin_cli.EXIT_OK
    advice = capsys.readouterr().out
    assert "access      owner-only" in advice
    assert "directory   owner-only" in advice
    assert r"-- run: scripts\admin.cmd protect --parent" in advice
    assert "access      owner-only\n" in advice, "a tight file gets no advice bolted on"
    assert "directory   owner-only\n" in advice
    assert "holds the database and the backups" in advice


def test_protect_leaves_the_directory_above_alone_until_it_is_asked_for(
    monkeypatch, tmp_path, capsys
):
    """``data`` holds the database and every backup, so narrowing it is not a side effect.

    The parent is where a deletion still comes from -- a folder's own access list cannot stop
    an account that may write to the folder above it -- which is why the verb exists. It is a
    much bigger blast radius than the credential directory, which is why no write and no plain
    ``protect`` reaches for it.
    """
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "data" / "admin"))
    settings = admin_cli.Settings.from_env()
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")

    seen: list = []
    real = privatefile.protect_directory

    def record(path):
        seen.append(Path(path))
        return real(path)

    monkeypatch.setattr(privatefile, "protect_directory", record)
    parent = Path(settings.admin_root).parent

    assert admin_cli.main(["protect"]) == admin_cli.EXIT_OK
    printed = capsys.readouterr().out
    assert seen == [Path(settings.admin_root)], "no --parent means nothing above the folder moves"
    assert "--parent" in printed, "but the owner is told the wider rule exists"

    assert admin_cli.main(["protect", "--parent"]) == admin_cli.EXIT_OK
    assert seen[-1] == parent, "asked for, and it is the last thing swept"
    assert "directory above" in capsys.readouterr().out
    assert privatefile.is_protected(privatefile.acl_state(parent)), (
        "the point of the flag: " + privatefile.acl_state(parent)
    )


def test_write_private_protects_a_credential_directory_it_creates(monkeypatch, tmp_path):
    """The rule behind the ``directory`` line, held at the CLI's own entry point.

    Without it a fresh install keeps an owner-only ``admin.json`` inside a folder every local
    account may write into, and nothing but a hand-run ``admin protect`` closes that.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    path = auth.credentials_path(settings)
    assert privatefile.is_protected(privatefile.acl_state(path)), privatefile.acl_state(path)
    assert privatefile.is_protected(privatefile.acl_state(path.parent)), (
        "the folder that holds every credential: " + privatefile.acl_state(path.parent)
    )
