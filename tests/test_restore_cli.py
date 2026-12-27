"""The promises :mod:`lexbrief.restore_cli` makes to a person standing at a console at 2 a.m.

:mod:`tests.test_restore` checks what the recovery module does to files. This checks what the command
line does to a person: the number it exits with, whether it wrote anything before being told to, and
whether the sentence it prints can actually be run. Each promise below is the module docstring turned
into an assertion:

1. **The exit code is the answer.** ``0`` the thing happened -- including a dry run that correctly wrote
   nothing and a drill that proved the route; ``1`` this machine got in the way -- no copies, a locked
   database, a bundle that no longer hashes; ``2`` the command was wrong. Asserted verb by verb, because
   a scheduled task branches on the number and cannot read a sentence.
2. **Nothing moves until ``--apply``.** The three write verbs are hashed against the whole data tree
   before and after, not against their own prose.
3. **``--json`` is one parseable object on stdout**, and a refusal's sentence goes to stderr, so a
   caller never has to strip a human paragraph out of a document.
4. **The recovery path needs no network and no model.** A transport bomb is armed and all eight verbs
   still answer, including ``snapshot --apply``, the only one that touches another folder.
5. **A secret is never printed.** ``snapshot`` and ``verify`` name files, sizes and hashes; the
   authenticator seed inside ``admin.json`` appears nowhere in either stream, in text or in ``--json``.
6. **Every hint is a command this parser accepts.** A refusal that ends in
   ``scripts\\restore.cmd <verb>`` is checked against the real verb list, because a hint pointing at a
   missing command is worse than no hint.
7. **The screen stays a screen.** Labels sit in a 22-column field and a longer one used to print flush
   against its value, which turns an aligned readout back into a line you have to parse by eye. Asserted
   at the printer, since every verb goes through it.

The builders come from :mod:`tests.test_restore` so both suites stand on the same fixture: a real
schema, built through :func:`lexbrief.storage.repo.connect`, with a real backup folder beside it.
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Iterable

import pytest

from lexbrief import restore_cli
from test_restore import _backup_named, _database, _rotating, _settings

EXIT_OK, EXIT_FAILED, EXIT_USAGE = (
    restore_cli.EXIT_OK,
    restore_cli.EXIT_FAILED,
    restore_cli.EXIT_USAGE,
)
READ_VERBS = ("status", "list", "show", "drill")
WRITE_VERBS = ("ensure", "snapshot", "restore")
ALL_VERBS = READ_VERBS + WRITE_VERBS + ("verify",)
SECRET = "JBSWY3DPEHPK3PXP-CLI-THROWAWAY-SEED"


def run(*argv: str) -> tuple[int, str, str]:
    """``(exit code, stdout, stderr)`` for one command line, with no subprocess in the way.

    ``SystemExit`` is folded into the code instead of escaping. That is what a console sees -- argparse
    leaves this way for ``--help`` and for a wrong verb -- and a helper that forced every caller into
    ``pytest.raises`` would make the streams hard to read, which is the half of the contract a person
    at 2 a.m. actually has to interpret.
    """
    out, err = _Capture(), _Capture()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = restore_cli.main(list(argv))
        except SystemExit as caught:
            code = 0 if caught.code is None else int(caught.code)
    return code, out.getvalue(), err.getvalue()


def _json_run(*argv: str) -> tuple[dict[str, Any], str]:
    """``--json`` means stdout is a document. Parsing it here is the assertion, not the setup."""
    code, out, err = run(*argv)
    payload = json.loads(out)
    assert isinstance(payload, dict), f"{argv}: stdout was not one JSON object"
    assert payload.get("action"), f"{argv}: no action in {out[:120]}"
    return payload, err


class _Capture(list):
    """A list of written chunks that also quacks like a text stream.

    Keeping the pieces apart matters: ``--json`` output is asserted as one document, and a stream that
    had already been flattened to a string would hide a second object printed after the first.

    ``__bool__`` is not decoration. :meth:`argparse.ArgumentParser._print_message` ends in
    ``file = file or sys.stderr``, so an *empty* fake stream is falsy and argparse quietly sends
    ``--help`` to the other stream -- the test then reads a stdout of zero length and concludes the
    tool is mute. A capture object that reports itself present is the minimum a fake stream owes the
    code under test.
    """

    def write(self, text: str) -> int:
        self.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def __bool__(self) -> bool:
        return True

    def getvalue(self) -> str:
        return "".join(self)


def _seed(monkeypatch, tmp_path, *, copies: int = 2, events: int = 6) -> Any:
    """A live database plus a rotation that is inside its own allowance."""
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), events)
    for index in range(copies):
        _backup_named(settings, _rotating(600 + 60 * index), max(1, events - 2 - index))
    return settings


def _tree(roots: Iterable[Path]) -> dict[str, str]:
    """Every file under ``roots``, hashed. The only honest way to say "that run wrote nothing"."""
    found: dict[str, str] = {}
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for item in sorted(root.rglob("*")):
            if item.is_file():
                found[str(item.relative_to(root))] = hashlib.sha256(item.read_bytes()).hexdigest()
    return found


def _bomb(monkeypatch) -> None:
    def explode(*_args, **_kwargs):
        raise AssertionError("the recovery path opened a socket")

    monkeypatch.setattr(socket.socket, "connect", explode)
    monkeypatch.setattr(socket, "create_connection", explode)


# -- 1. the exit code ---------------------------------------------------------------


@pytest.mark.parametrize("verb", READ_VERBS)
def test_a_read_verb_exits_zero_when_there_is_something_to_read(monkeypatch, tmp_path, verb):
    _seed(monkeypatch, tmp_path)
    code, out, err = run(verb)
    assert code == EXIT_OK, f"{verb}: {out}{err}"


def test_status_exits_zero_on_a_healthy_folder_and_one_on_an_empty_one(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    code, out, err = run("status")
    assert code == EXIT_OK, out + err
    assert "verdict" in out
    assert "a restore goes back" in out
    empty = _settings(monkeypatch, tmp_path / "elsewhere")
    _database(Path(empty.database_file), 3)
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(Path(empty.data_root)))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(empty.database_file))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(empty.backups_root))
    code, out, err = run("status")
    assert code == EXIT_FAILED
    assert "nothing to restore from" in out, out


@pytest.mark.parametrize("verb", ("list", "show", "drill"))
def test_a_read_verb_with_nothing_to_read_exits_one_and_says_why(monkeypatch, tmp_path, verb):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 3)
    code, out, err = run(verb)
    assert code == EXIT_FAILED
    assert (out + err).strip(), "a non-zero exit with no sentence is not an answer"


def test_a_missing_file_named_to_show_is_a_finding_not_a_traceback(monkeypatch, tmp_path):
    _seed(monkeypatch, tmp_path)
    code, out, err = run("show", "lexbrief-20260101T000000000000Z.db")
    assert code == EXIT_FAILED
    assert "is not a file" in err


def test_restore_exits_zero_for_a_clean_plan_and_one_when_the_database_is_held(monkeypatch, tmp_path):
    import sqlite3

    settings = _seed(monkeypatch, tmp_path)
    code, out, err = run("restore")
    assert code == EXIT_OK and "nothing written" in out
    live = Path(settings.database_file)
    holder = sqlite3.connect(str(live), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        code, out, err = run("restore", "--apply")
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert code == EXIT_FAILED
    assert "locked" in (out + err).lower()
    assert "Ctrl+C" in out + err, "the refusal has to name the thing to stop"


@pytest.mark.parametrize(
    "argv",
    (
        ["no-such-verb"],
        ["status", "--apply"],
        ["list", "--limit", "not-a-number"],
        ["snapshot"],  # --to is required
        ["verify"],
        ["show", "--limit", "3"],
    ),
)
def test_a_wrong_command_exits_two(monkeypatch, tmp_path, argv):
    _seed(monkeypatch, tmp_path)
    code, out, err = run(*argv)
    assert code == EXIT_USAGE, f"{argv} exited {code}, not 2"
    assert (out + err).strip(), "a usage error that prints nothing leaves the caller guessing"


def test_the_command_line_documents_itself_and_exits_cleanly(monkeypatch, tmp_path):
    """``--help`` is the only thing a person types before reading the RUNBOOK.

    The stream is part of the promise: a caller who redirects ``restore.cmd --help`` into a file to read
    it on another machine gets an empty file if the text went to stderr -- and argparse chooses the
    stream by asking whether the caller's stdout is truthy, which is why the fake stream above defines
    ``__bool__``.
    """
    _seed(monkeypatch, tmp_path)
    code, out, err = run("--help")
    assert code == EXIT_OK, "help is not an error"
    assert out and not err, f"--help wrote {len(out)} to stdout and {len(err)} to stderr"
    for verb in ALL_VERBS:
        assert f"{{{verb}" in out or f" {verb}" in out, f"{verb} is missing from the help"
    # The top-level page only lists verbs; the flags live one level down. A person who is told to add
    # --apply has to be able to find it, so each verb's own page is checked for what it accepts.
    for verb in ALL_VERBS:
        code, page, err = run(verb, "--help")
        assert code == EXIT_OK, f"{verb} --help exited {code}"
        assert "--json" in page, f"{verb} --help does not mention --json"
    for verb in WRITE_VERBS:
        assert "--apply" in run(verb, "--help")[1], f"{verb} --help hides the flag that makes it write"
    assert "--cloud-acknowledged" in run("snapshot", "--help")[1]


# -- 2. nothing moves until --apply -------------------------------------------------


def test_the_write_verbs_write_nothing_until_told_to(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    target = tmp_path / "keys"
    _credentials_with_secret(settings)
    roots = [Path(settings.data_root), target]
    for argv in (["ensure"], ["snapshot", "--to", str(target)], ["restore"]):
        before = _tree(roots)
        code, out, err = run(*argv)
        assert code == EXIT_OK, out + err
        assert _tree(roots) == before, f"{argv[0]} wrote files during a dry run"
        assert "dry run" in out, f"{argv[0]} did not say which mode it ran in"


def test_ensure_apply_takes_a_copy_and_dry_run_names_the_age_it_measured(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path, copies=0)
    # 30 s of margin: the copy's age is int(now - mtime) truncated, so a stamp exactly 21 h old can
    # read back as 20 h 59 m when the fixture and the command share one Windows clock tick.
    stale = _backup_named(settings, _rotating(21 * 3600 + 30), 2)
    assert stale.is_file()
    code, out, err = run("ensure", "--max-age-hours", "1")
    assert code == EXIT_OK, out + err
    assert "dry run" in out and "21 h" in out, out
    assert "free space" in out, "a run that would copy has to say there is room for it"
    copies = list(Path(settings.backups_root).glob("lexbrief-*.db"))
    code, out, err = run("ensure", "--max-age-hours", "1", "--apply")
    assert code == EXIT_OK, out + err
    assert "copied" in out and "quick_check" in out
    taken = list(Path(settings.backups_root).glob("lexbrief-*.db"))
    assert len(taken) == len(copies) + 1
    # A fresh folder is now inside the allowance, and the second call says so without copying again.
    code, out, err = run("ensure", "--max-age-hours", "20", "--apply")
    assert code == EXIT_OK and "inside the" in out
    assert len(list(Path(settings.backups_root).glob("lexbrief-*.db"))) == len(taken)


def test_snapshot_apply_writes_and_verify_passes_then_notices_a_tamper(
    monkeypatch, tmp_path
):
    settings = _seed(monkeypatch, tmp_path)
    target = tmp_path / "keys"
    _credentials_with_secret(settings)
    code, out, err = run("snapshot", "--to", str(target), "--apply")
    assert code == EXIT_OK, out + err
    assert (target / "admin.json").is_file() and (target / "lexbrief-credentials.txt").is_file()
    assert "verify --to" in out, "the next command should be printed by the last one"
    code, out, err = run("verify", "--to", str(target))
    assert code == EXIT_OK and "owner-only" in out
    (target / "admin.json").write_text('{"admin_id": "someone-else"}', encoding="utf-8")
    code, out, err = run("verify", "--to", str(target))
    assert code == EXIT_FAILED
    assert "FAIL" in out


def test_restore_apply_swaps_the_file_and_keeps_the_one_it_replaced(monkeypatch, tmp_path):
    from lexbrief import restore

    settings = _seed(monkeypatch, tmp_path, events=9)
    live = Path(settings.database_file)
    source = sorted(Path(settings.backups_root).glob("lexbrief-*.db"))[0]  # the older copy, 6 events
    assert restore.inspect_copy(source)["rows"]["events"] == 6
    code, out, err = run("restore", "--from", source.name, "--apply")
    assert code == EXIT_OK, out + err
    assert "kept previous" in out
    kept = list(live.parent.glob(f"{live.name}.before-restore-*"))
    assert kept, "the database it replaced has to survive the restore"
    # The end-to-end claim, in both directions: the live file is now the copy, and the nine events that
    # were on it are still on disk under their own name.
    assert restore.inspect_copy(live)["rows"]["events"] == 6
    assert restore.inspect_copy(kept[0])["rows"]["events"] == 9
    # And the newest thing in the rotation is the safety copy the restore took before it started.
    code, out, err = run("show")
    assert code == EXIT_OK and "events=9" in out, out


# -- 3. --json ----------------------------------------------------------------------


@pytest.mark.parametrize("verb", ALL_VERBS)
def test_json_is_one_object_even_when_the_verb_refused(monkeypatch, tmp_path, verb):
    settings = _seed(monkeypatch, tmp_path)
    argv = [verb, "--json"]
    if verb == "snapshot":
        _credentials_with_secret(settings)
        argv += ["--to", str(tmp_path / "keys")]
    if verb == "verify":
        argv += ["--to", str(tmp_path / "keys")]
    payload, err = _json_run(*argv)
    assert payload["action"], verb
    assert verb not in {"restore"} or payload["live_database"]


def test_a_refusal_leaves_stdout_parseable_and_puts_the_sentence_on_stderr(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    live = Path(settings.database_file)
    import sqlite3

    holder = sqlite3.connect(str(live), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        payload, err = _json_run("restore", "--apply", "--json")
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert payload["ok"] is False and payload["performed"] is False
    assert payload["refusals"], "the machine-readable answer needs the reason too"
    assert "lexbrief-restore:" in err


def test_json_output_survives_an_empty_folder(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 2)
    for verb in ("status", "list", "drill"):
        payload, err = _json_run(verb, "--json")
        assert isinstance(payload, dict), verb


# -- 4. no network, no model --------------------------------------------------------


def test_no_verb_opens_a_socket(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    _credentials_with_secret(settings)
    _bomb(monkeypatch)
    target = tmp_path / "keys"
    assert run("status")[0] == EXIT_OK
    assert run("list")[0] == EXIT_OK
    assert run("show")[0] == EXIT_OK
    assert run("drill")[0] == EXIT_OK
    assert run("ensure")[0] == EXIT_OK
    assert run("snapshot", "--to", str(target))[0] == EXIT_OK
    assert run("snapshot", "--to", str(target), "--apply")[0] == EXIT_OK
    assert run("verify", "--to", str(target))[0] == EXIT_OK
    assert run("restore")[0] == EXIT_OK


def test_the_drill_verb_reports_the_time_it_took(monkeypatch, tmp_path):
    """An owner deciding whether to run this in front of the panel wants to know it is seconds."""
    _seed(monkeypatch, tmp_path)
    code, out, err = run("drill")
    assert code == EXIT_OK, out + err
    assert re.search(r"\(\d+(\.\d+)?s\)", out), out


# -- 5. a secret is never printed ---------------------------------------------------


def _credentials_with_secret(settings) -> Path:
    root = Path(settings.admin_root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "admin.json"
    path.write_text(
        json.dumps({"admin_id": "editor", "totp_secret": SECRET, "secret_hash": "x" * 32}),
        encoding="utf-8",
    )
    (root / "totp_seen.json").write_text('{"used": []}', encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "argv",
    (
        ["status"],
        ["status", "--json"],
        ["snapshot", "--to", "{target}"],
        ["snapshot", "--to", "{target}", "--apply"],
        ["snapshot", "--to", "{target}", "--apply", "--json"],
        ["verify", "--to", "{target}"],
        ["verify", "--to", "{target}", "--json"],
    ),
)
def test_no_verb_prints_a_credential_value(monkeypatch, tmp_path, argv):
    settings = _seed(monkeypatch, tmp_path)
    _credentials_with_secret(settings)
    target = tmp_path / "keys"
    code, out, err = run(*[item.format(target=str(target)) for item in argv])
    blob = out + err
    assert SECRET not in blob
    assert "totp_secret" not in blob, "even the key name would say too much about the file"
    assert code in (EXIT_OK, EXIT_FAILED)


def test_status_reports_the_credential_file_exists_without_reading_it(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    path = _credentials_with_secret(settings)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    code, out, err = run("status")
    assert code == EXIT_OK and "admin.json" in out and "present" in out
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_a_snapshot_refuses_a_synced_target_and_the_refusal_says_what_it_means(
    monkeypatch, tmp_path
):
    settings = _seed(monkeypatch, tmp_path)
    _credentials_with_secret(settings)
    target = tmp_path.parent / "OneDrive" / "keys"
    code, out, err = run("snapshot", "--to", str(target))
    assert code == EXIT_FAILED
    assert "--cloud-acknowledged" in out + err
    assert not target.exists(), "a refusal may not create the folder either"


# -- 6. a hint is a promise ---------------------------------------------------------


def test_every_command_the_output_suggests_is_a_verb_this_parser_takes(monkeypatch, tmp_path):
    settings = _seed(monkeypatch, tmp_path)
    _credentials_with_secret(settings)
    keys = tmp_path / "keys"
    empty = _settings(monkeypatch, tmp_path / "bare")
    _database(Path(empty.database_file), 2)
    output = []
    for verb in ALL_VERBS:
        # Two verbs take a mandatory folder; running them without it is an argparse error, and this
        # test wants each verb's own prose rather than the parser's complaint about the test.
        needs = ("--to", str(keys)) if verb in ("snapshot", "verify") else ()
        for extra in ([], ["--json"]):
            code, out, err = run(verb, *needs, *extra)
            assert code in (EXIT_OK, EXIT_FAILED), f"{verb} {extra} exited {code}: usage is not prose"
            output.append(out + err)
    text = "\n".join(output)
    suggested = set(re.findall(r"restore\.cmd (\w+)", text))
    assert suggested, "these commands are supposed to point at the next step"
    accepted = set(_verb_names())
    assert suggested <= accepted, f"the CLI suggests verbs it does not implement: {suggested - accepted}"
    # The other hint in the refusals belongs to the publishing command line, which does exist.
    assert Path("scripts/publish.cmd").is_file() or "publish.cmd" not in text


def _verb_names() -> list[str]:
    parser = restore_cli.build_parser()
    for action in parser._actions:
        if type(action).__name__ == "_SubParsersAction":
            return list(action.choices)
    return []


def test_the_documented_verbs_are_the_implemented_ones():
    assert set(_verb_names()) == set(ALL_VERBS)


def test_the_scripts_wrapper_is_the_same_entry_point():
    """``scripts\\restore.cmd`` and ``scripts/restore.py`` have to reach the same ``main``."""
    root = Path(__file__).resolve().parents[1]
    wrapper = root / "scripts" / "restore.py"
    assert wrapper.is_file()
    body = wrapper.read_text(encoding="utf-8")
    assert "from lexbrief.restore_cli import main" in body, "the wrapper imports some other main"
    assert "raise SystemExit(main())" in body, "the wrapper swallows the exit code"
    # A wrapper whose own examples name a verb the parser does not have teaches a failing command line.
    examples = set(re.findall(r"restore\.py (\w+)", body))
    assert examples <= set(_verb_names()), f"scripts/restore.py advertises {examples - set(_verb_names())}"
    cmd = root / "scripts" / "restore.cmd"
    cmd_body = cmd.read_text(encoding="utf-8")
    assert "restore.py" in cmd_body and "python.exe" in cmd_body


# -- 7. the screen ------------------------------------------------------------------


def test_an_overlong_label_cannot_run_into_its_value():
    """The alignment is the readable part, and a long label used to destroy it.

    ``_say`` pads the label column to 22, so the step name :mod:`lexbrief.restore` calls
    ``write and check the staging copy`` -- 32 characters -- printed flush against the path after it:
    ``restore  write and check the staging copyC:\\LexBrief\\.scratch\\…restoring-…Z``. Found by reading
    the real ``restore --apply`` screen, which is the only place that step name appears. A label too
    wide for its column has to buy itself a space, not lose one.
    """
    label, value = "write and check the staging copy", "C:\\data\\lexbrief.db.restoring-Z"
    buffer = _Capture()
    with redirect_stdout(buffer):
        restore_cli._say("restore", label, value)
    line = buffer.getvalue().rstrip("\n")
    assert line.startswith("restore  "), repr(line)
    assert f"{label} {value}" in line, repr(line)
    assert f"{label}{value}" not in line, "the value was glued to the label"
    short = _Capture()
    with redirect_stdout(short):
        restore_cli._say("restore", "from", "C:\\x.db")
    line = short.getvalue().rstrip("\n")
    assert line.startswith("restore  from"), repr(line)
    assert line[31:] == "C:\\x.db", f"the value column is 9 + 22 = 31, got {line!r}"
