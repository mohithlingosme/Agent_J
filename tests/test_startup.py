"""Tests for the boot-path readiness check and the cold-start benchmark.

``schtasks``, ``tasklist`` and the model are all outside the process, so the tests feed the module
canned tool output instead of calling the tools. That is the point of the split: the parsing and the
verdicts are what an owner relies on, and a wrong verdict is a wrong action taken at 07:00.
"""

from __future__ import annotations

import inspect
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lexbrief import startup
from lexbrief.startup import (
    EXIT_ATTENTION,
    EXIT_OK,
    EXIT_USAGE,
    PROVIDER_RETRY_MINUTES,
    TASK_NAME,
    _decode,
    _namespaces,
    _row,
    _worst,
    build_parser,
    check,
    main,
    render_bench,
    render_check,
    render_path,
    task_last_result,
    task_registration,
)
import xml.etree.ElementTree as ET


TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>LexBrief journalist pass</Description>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>LATITUDE\\mohit</UserId>
      <LogonType>%(logon)s</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>%(overlap)s</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT15M</Interval>
      <Count>2</Count>
    </RestartOnFailure>
    <StartWhenAvailable>true</StartWhenAvailable>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>C:\\LexBrief\\scripts\\run_journalist.cmd</Command>
      <Arguments>--keep-awake</Arguments>
      <WorkingDirectory>C:\\LexBrief</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""

TASK_LISTING = f"""\
TaskName:      \\{TASK_NAME}
Next Run Time: 12/12/2026 21:22:49
Status:        Ready
Last Run Time: 12/12/2026 20:04:54
Last Result:   -1073741510
"""


class Settings:
    """The attributes the checks read, without importing the real config layer."""

    def __init__(self, tmp_path: Path) -> None:
        self.data_root = tmp_path / "data"
        self.database_file = self.data_root / "lexbrief.db"
        self.logs_root = self.data_root / "logs"
        self.backups_root = self.data_root / "backups"
        self.min_free_ram_mb = 1500


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path)


@pytest.fixture
def database(settings):
    """A real schema, because ``check`` reads real columns."""
    from lexbrief.storage.repo import Repository, connect

    repo = Repository(connect(settings.database_file))
    return repo


def fake_tools(monkeypatch, *, xml=None, listing=None, tasklist=""):
    def _run(cmd, *, cwd=None, timeout=60.0):
        joined = " ".join(cmd)
        if "/xml" in joined:
            return xml if xml is not None else ""
        if "/fo" in joined and "/v" in joined:
            return listing if listing is not None else ""
        if cmd and cmd[0] == "tasklist":
            return tasklist
        return ""

    monkeypatch.setattr(startup, "_run", _run)


# ---------------------------------------------------------------------------
# helpers


def test_decode_follows_the_bom_not_a_guess():
    text = "TaskName: \\LexBrief Journalist"
    assert _decode(text.encode("utf-16-le")) == text
    assert _decode(b"\xff\xfe" + text.encode("utf-16-le")) == text
    assert _decode(b"\xfe\xff" + text.encode("utf-16-be")) == text
    assert _decode(text.encode("utf-8")) == text
    # UTF-16LE without a BOM still has NUL bytes in its first 64, which is the sniff that works.
    assert _decode("Last Result: 0".encode("utf-16-le")) == "Last Result: 0"
    assert "\ufffd" in _decode(b"\xc3\x28")


def test_decode_does_not_mangle_the_oem_page():
    # /fo list is not UTF-16; treating it as UTF-16 "decodes cleanly" into nonsense.
    raw = "Next Run Time:  12/12/2026 21:22:49\r\n".encode("cp850")
    assert _decode(raw) == raw.decode("cp850")


def test_namespaces_are_stripped_only_when_present():
    qualified = ET.fromstring('<root xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"><a/></root>')
    plain = ET.fromstring("<root><a/></root>")
    assert _namespaces(qualified) == "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    assert _namespaces(plain) == ""


def test_rows_are_shaped_and_the_worst_grade_wins():
    assert _row("ok", "name", "detail") == {
        "name": "name",
        "verdict": "ok",
        "detail": "detail",
        "action": "",
    }
    assert _worst([_row("ok", "a", ""), _row("info", "b", "")]) == "ok"
    assert _worst([_row("ok", "a", ""), _row("warn", "b", "")]) == "warn"
    assert _worst([_row("warn", "a", ""), _row("fail", "b", "")]) == "fail"
    assert _worst([]) == "ok"


def test_the_retry_interval_mirrors_the_gateway_default():
    from lexbrief.ai.gateway import ModelGateway

    defaults = {
        name: parameter.default
        for name, parameter in inspect.signature(ModelGateway.__init__).parameters.items()
    }
    assert defaults["retry_in_minutes"] == PROVIDER_RETRY_MINUTES


# ---------------------------------------------------------------------------
# the scheduled task, as the system has it


def test_task_registration_reads_the_namespace_qualified_xml(monkeypatch):
    fake_tools(monkeypatch, xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "IgnoreNew"})

    task = task_registration()

    assert task["registered"] is True
    assert task["logon_type"] == "InteractiveToken"
    assert task["session_bound"] is True
    assert task["run_level"] == "LeastPrivilege"
    assert task["command"].endswith("run_journalist.cmd")
    assert task["arguments"] == "--keep-awake"
    assert task["working_directory"] == "C:\\LexBrief"
    assert task["execution_time_limit"] == "PT0S"
    assert task["multiple_instances"] == "IgnoreNew"
    assert task["start_when_available"] is True
    assert task["stop_on_battery"] is False
    assert task["disallowed_on_battery"] is False
    assert task["restart_count"] == "2"


def test_an_s4u_task_is_not_session_bound(monkeypatch):
    fake_tools(monkeypatch, xml=TASK_XML % {"logon": "S4U", "overlap": "IgnoreNew"})

    task = task_registration()

    assert task["logon_type"] == "S4U"
    assert task["session_bound"] is False


def test_missing_fields_fall_back_to_the_windows_defaults(monkeypatch):
    fake_tools(monkeypatch, xml='<Task xmlns="x"><Principals/></Task>')

    task = task_registration()

    assert task["registered"] is True
    assert task["logon_type"] == ""
    assert task["run_level"] == "Limited"
    assert task["execution_time_limit"] == "PT72H (default)"
    assert task["multiple_instances"] == "Parallel"
    assert task["restart_count"] == "0"


@pytest.mark.parametrize(
    "output, detail",
    [
        ("", "no output"),
        ("ERROR: The system cannot find the file specified.\r\n", "ERROR: The system cannot find"),
        ("<Task><broken>", "unparseable XML"),
    ],
)
def test_an_unreadable_task_says_so_instead_of_reporting_defaults(monkeypatch, output, detail):
    fake_tools(monkeypatch, xml=output)

    task = task_registration()

    assert task["registered"] is False
    assert task["detail"].startswith(detail)


def test_the_last_result_is_translated_not_just_printed(monkeypatch):
    fake_tools(monkeypatch, listing=TASK_LISTING)

    result = task_last_result()

    assert result["last_run"] == "12/12/2026 20:04:54"
    assert result["next_run"] == "12/12/2026 21:22:49"
    assert result["last_result_raw"] == "-1073741510"
    assert result["last_result"] == "0xC000013A"
    assert "STATUS_CONTROL_C_EXIT" in result["meaning"]


@pytest.mark.parametrize(
    "raw, code, meaning",
    [
        ("0", "0x00000000", "the pass ran and returned 0"),
        ("1", "0x00000001", "attention"),
        ("267009", "0x00041301", ""),
        ("N/A", "", ""),
    ],
)
def test_other_last_results_are_decoded_as_far_as_they_go(monkeypatch, raw, code, meaning):
    fake_tools(monkeypatch, listing=f"Last Run Time: x\nLast Result:   {raw}\n")

    result = task_last_result()

    assert result["last_result"] == code
    assert meaning in result["meaning"]


# ---------------------------------------------------------------------------
# the boot chain


def test_the_boot_chain_is_ordered_and_names_its_dependencies(monkeypatch, startup_shortcut):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "IgnoreNew"},
        tasklist='"ollama.exe","1234","Console"|"OllamaWeb"  ollama_llama_server.exe',
    )
    startup_shortcut.parent.mkdir(parents=True)
    startup_shortcut.write_bytes(b"\x00")

    links = startup.boot_inventory()

    assert [link["step"] for link in links] == [1, 2, 3, 4, 5, 6]
    assert [link["link"] for link in links][1].startswith("Ollama tray app")
    assert links[1]["state"] == "present"
    assert links[2]["state"] == "answering"
    assert links[3]["state"] == "warm"
    assert links[4]["state"] == "registered"
    assert "owner's logon session (InteractiveToken)" in links[4]["depends_on"]
    assert links[5]["depends_on"].endswith("python.exe present")


def test_a_missing_shortcut_and_a_quiet_port_are_visible(monkeypatch, startup_shortcut):
    fake_tools(monkeypatch, xml="", tasklist='"svchost.exe","9","Services"')

    links = startup.boot_inventory()

    assert [link["state"] for link in links] == [
        "assumed",
        "absent",
        "not answering",
        "cold",
        "not registered",
    ]
    assert len(links) == 5, "step 6 only exists when there is a task to run"


# ---------------------------------------------------------------------------
# check sections


def test_lock_rows_distinguish_a_free_lock_from_a_stale_one(monkeypatch, settings):
    from lexbrief import locks

    settings.logs_root.mkdir(parents=True)
    held = settings.logs_root / "journalist" / "journalist.lock"
    held.parent.mkdir(parents=True)
    held.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(locks, "read_holder", lambda path: {"pid": 13164, "started_at": "20:04:54"})
    monkeypatch.setattr(locks, "is_stale", lambda path: True)

    rows = startup._check_locks(settings)

    assert [row["verdict"] for row in rows] == ["warn", "ok", "ok"]
    assert "pid 13164" in rows[0]["detail"]
    assert "reclaim_stale" in rows[0]["detail"]
    assert rows[0]["action"]
    assert [row["name"] for row in rows] == [
        "lock journalist.lock",
        "lock controller.lock",
        "lock generate.lock",
    ]


def test_a_live_holder_is_not_reported_as_a_problem(monkeypatch, settings):
    from lexbrief import locks

    held = settings.logs_root / "ai" / "generate.lock"
    held.parent.mkdir(parents=True)
    held.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(locks, "read_holder", lambda path: {"pid": 4242, "started_at": "21:00:00"})
    monkeypatch.setattr(locks, "is_stale", lambda path: False)

    rows = startup._check_locks(settings)

    assert rows[2]["verdict"] == "ok"
    assert "held live by pid 4242 since 21:00:00" in rows[2]["detail"]


def test_the_ram_rows_compare_against_the_render_floor_and_the_model_load(monkeypatch, settings):
    monkeypatch.setattr(startup, "_free_mb", lambda: 3787.4)

    rows = startup._check_ram(settings)

    assert [row["verdict"] for row in rows] == ["ok", "ok"]
    assert "3787 MB free against the 1500 MB browser floor" in rows[0]["detail"]


def test_low_memory_fails_the_render_row_and_warns_the_model_row(monkeypatch, settings):
    monkeypatch.setattr(startup, "_free_mb", lambda: 900.0)

    rows = startup._check_ram(settings)

    assert rows[0]["verdict"] == "fail"
    assert "close the browser tabs" in rows[0]["action"]
    assert rows[1]["verdict"] == "warn"


def test_unmeasurable_memory_is_a_warning_not_a_pass(monkeypatch, settings):
    monkeypatch.setattr(startup, "_free_mb", lambda: None)

    rows = startup._check_ram(settings)

    assert len(rows) == 1
    assert rows[0]["verdict"] == "warn"


PROVIDER_INSERT = (
    "INSERT INTO providers (provider_id, label, capability, state, detail, updated_at, checked_at) "
    "VALUES ('ollama', 'Local model', 'model', ?, ?, ?, ?)"
)


def stamp(minutes_ago: float = 0.0) -> str:
    return time.strftime(
        "%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - minutes_ago * 60)
    )


def test_provider_state_age_is_measured_against_the_retry_interval(database, settings):
    rows = startup._check_provider(settings)
    assert rows[0]["verdict"] == "warn"
    assert "no model provider has ever been observed" in rows[0]["detail"]

    database.conn.execute(PROVIDER_INSERT, ("FREE_AND_AVAILABLE", "ok", stamp(), stamp()))
    rows = startup._check_provider(settings)
    assert rows[0]["verdict"] == "ok"
    assert "FREE_AND_AVAILABLE since" in rows[0]["detail"]
    assert "min old, retry interval 30.0 min" in rows[0]["detail"]

    database.conn.execute(
        "UPDATE providers SET state = 'TEMPORARILY_UNAVAILABLE', updated_at = ? "
        "WHERE provider_id = 'ollama'",
        (stamp(52.0),),
    )
    rows = startup._check_provider(settings)
    assert rows[0]["verdict"] == "warn"
    assert "latch is past its interval" in rows[0]["action"]

    database.conn.execute(
        "UPDATE providers SET updated_at = ? WHERE provider_id = 'ollama'", (stamp(),)
    )
    rows = startup._check_provider(settings)
    assert rows[0]["verdict"] == "ok", "a fresh latch is expected, not a finding"


def test_a_provider_row_with_an_unparseable_stamp_still_reports_the_state(database, settings):
    database.conn.execute(PROVIDER_INSERT, ("UNAVAILABLE", "no port", "whenever", "whenever"))

    rows = startup._check_provider(settings)

    assert rows[0]["verdict"] == "ok"
    assert "UNAVAILABLE since whenever" in rows[0]["detail"]
    assert "min old" not in rows[0]["detail"]


def grow_wal(database_file: Path, conn, target_mb: float) -> int:
    """Push the write-ahead log past a size by committing real frames, with the writer still open."""
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.execute("CREATE TABLE IF NOT EXISTS wal_filler (payload BLOB)")
    wal = Path(str(database_file) + "-wal")
    chunk = bytes(2 * 1024 * 1024)
    for _ in range(80):
        if wal.stat().st_size >= target_mb * 1048576:
            break
        conn.execute("INSERT INTO wal_filler (payload) VALUES (?)", (chunk,))
    return wal.stat().st_size


def test_the_database_check_never_opens_the_live_file_for_writing(
    database, settings, monkeypatch
):
    before = settings.database_file.stat().st_mtime_ns
    observed: list[tuple[tuple, dict]] = []
    real_connect = sqlite3.connect

    def spy(*args, **kwargs):
        observed.append((args, kwargs))
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    rows = startup._check_database(settings)

    assert rows[0]["verdict"] == "ok", rows[0]["detail"]
    assert "journal_mode=" in rows[0]["detail"]
    assert observed, "no open means nothing was checked"
    for args, kwargs in observed:
        assert str(args[0]).endswith("?mode=ro"), args
        assert kwargs.get("uri") is True, "mode=ro only means anything with uri=True"
    assert settings.database_file.stat().st_mtime_ns == before


def test_a_missing_database_is_a_failure_the_owner_can_act_on(settings):
    rows = startup._check_provider(settings)
    assert rows[0]["verdict"] == "fail"
    assert "no database at" in rows[0]["detail"]
    assert startup._check_database(settings)[0]["verdict"] == "fail"


def test_a_corrupt_file_is_reported_not_raised(settings):
    settings.data_root.mkdir(parents=True)
    settings.database_file.write_bytes(b"this is not a database")

    rows = startup._check_database(settings)

    assert rows[0]["verdict"] == "fail"
    assert "cannot even read it" in rows[0]["detail"]


def test_a_large_wal_is_a_warning_about_an_open_connection(database, settings):
    size = grow_wal(settings.database_file, database.conn, 1.0)
    assert size >= 1024 * 1024

    rows = startup._check_database(settings)

    assert [row["name"] for row in rows] == ["database readable", "write-ahead log"]
    assert rows[1]["verdict"] == "ok", "1 MB of WAL is nothing; 64 MB means somebody is holding it"

    grow_wal(settings.database_file, database.conn, 70.0)
    rows = startup._check_database(settings)
    assert rows[1]["verdict"] == "warn"
    assert "MB uncheckpointed" in rows[1]["detail"]
    assert "restore.cmd drill" in rows[1]["action"]


def test_task_check_names_the_exposure_found_on_2026_12_12(monkeypatch, settings):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "Parallel"},
        listing=TASK_LISTING,
    )

    rows = startup._check_task(settings)
    verdicts = {row["name"]: row for row in rows}

    assert "scheduled task" in verdicts
    assert "12/12/2026 21:22:49" in verdicts["scheduled task"]["detail"]
    assert "-1073741510 0xC000013A" in verdicts["scheduled task"]["detail"]
    assert verdicts["last pass ended by an outside event"]["verdict"] == "warn"
    assert "let the schedule run it" in verdicts["last pass ended by an outside event"]["action"]
    assert verdicts["task session binding"]["verdict"] == "warn"
    assert "console_guard" in verdicts["task session binding"]["action"]
    assert verdicts["task overlap policy"]["verdict"] == "warn"


def test_a_clean_s4u_task_with_a_zero_result_is_only_ok(monkeypatch, settings):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "S4U", "overlap": "IgnoreNew"},
        listing=f"Next Run Time: tomorrow\nLast Run Time: today\nLast Result: 0\n",
    )

    rows = startup._check_task(settings)
    checked = [row for row in rows if row["verdict"] != "info"]

    assert [row["verdict"] for row in checked] == ["ok"]
    assert "0x00000000" in checked[0]["detail"]
    assert rows[-1]["name"] == "last guarded pass"
    assert "no pass has run since" in rows[-1]["detail"], (
        "an empty log tail is reported as the absence of a guarded pass, never as a guard working"
    )


def test_an_unregistered_task_is_a_failure_with_the_installer_command(monkeypatch, settings):
    fake_tools(monkeypatch, xml="")

    rows = startup._check_task(settings)

    assert rows[0]["verdict"] == "fail"
    assert "install_journalist_task.ps1" in rows[0]["action"]


def test_a_task_that_refuses_the_battery_is_called_out(monkeypatch, settings):
    fake_tools(
        monkeypatch,
        xml=TASK_XML.replace(
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>",
            "<DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>",
        )
        % {"logon": "S4U", "overlap": "IgnoreNew"},
        listing="Last Result: 0\n",
    )

    rows = startup._check_task(settings)

    assert [row["name"] for row in rows if row["verdict"] != "info"] == [
        "scheduled task",
        "battery policy",
    ]


def write_guard_log(settings, *lines: str) -> None:
    settings.logs_root.mkdir(parents=True, exist_ok=True)
    (settings.logs_root / "journalist.log").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def test_a_terminated_pass_is_paired_with_the_guard_line_or_the_absence_of_one(
    monkeypatch, settings
):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "IgnoreNew"},
        listing=TASK_LISTING,
    )
    write_guard_log(
        settings,
        "2026-12-12T15:52:53+00:00 journalist pass console guard installed (console window 0x1C70488)",
        "2026-12-12T16:41:02+00:00 journalist pass terminated by logoff at 2026-12-12T16:41:02Z, "
        "recorded by the console guard; locks released: generate.lock; run row: finished as abandoned",
    )

    rows = startup._check_task(settings)
    verdicts = {row["name"]: row for row in rows}

    paired = verdicts["guard record for that event"]
    assert paired["verdict"] == "ok"
    assert "terminated by logoff" in paired["detail"]
    assert verdicts["last guarded pass"]["detail"].endswith("0x1C70488)")


def test_a_termination_the_guard_never_wrote_about_says_so_and_names_the_fallback(
    monkeypatch, settings
):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "IgnoreNew"},
        listing=TASK_LISTING,
    )

    rows = startup._check_task(settings)
    verdicts = {row["name"]: row for row in rows}

    missing = verdicts["guard record for that event"]
    assert missing["verdict"] == "warn"
    assert "no console-guard line" in missing["detail"]
    assert "maintenance reclaims it" in missing["action"]


def test_last_log_line_reads_the_tail_and_survives_a_missing_file(tmp_path):
    settings = type("S", (), {"logs_root": tmp_path})()

    assert startup.last_log_line(settings, "journalist", "console guard") == ""

    write_guard_log(
        settings,
        "old line about console guard installed",
        *[f"2026-12-12 filler line number {n}" for n in range(4000)],
        "2026-12-12T16:00:00+00:00 journalist pass console guard installed (console window 0x2)",
        "2026-12-12T16:05:00+00:00 journalist pass console guard installed (console window 0x3)",
    )
    newest = startup.last_log_line(settings, "journalist", "console guard")
    assert newest.endswith("0x3)"), "the newest match, not the first one in the file"

    # A match that has scrolled out of the tail window is honestly reported as absent:
    # this row answers "has the current pass been guarded", not "has this machine ever".
    assert startup.last_log_line(settings, "journalist", "old line", window=200) == ""


def test_boot_links_report_the_shortcut_the_port_and_the_session(monkeypatch, startup_shortcut):
    fake_tools(monkeypatch, tasklist='"ollama.exe","4321","Console","Running"')

    rows = startup._check_boot_links(settings)
    by_name = {row["name"]: row for row in rows}

    assert by_name["Ollama autostart"]["verdict"] == "fail"
    assert "every pass after a reboot finds no provider" in by_name["Ollama autostart"]["action"]
    assert by_name["Ollama running now"]["verdict"] == "ok"
    assert by_name["model resident"]["verdict"] == "info"
    assert "the next call pays the model load" in by_name["model resident"]["detail"]


def test_a_warm_model_is_reported_as_warm(monkeypatch, startup_shortcut):
    fake_tools(
        monkeypatch,
        tasklist='"ollama.exe","1","Console"\n"ollama_llama_server.exe","2","Console"',
    )
    startup_shortcut.parent.mkdir(parents=True)
    startup_shortcut.write_bytes(b"\x00")

    rows = {row["name"]: row for row in startup._check_boot_links()}

    assert rows["Ollama autostart"]["verdict"] == "ok"
    assert "model is warm" in rows["model resident"]["detail"]


def test_the_name_ollama_0_40_actually_uses_counts_as_warm(monkeypatch, startup_shortcut):
    """Measured on this machine on 2026-12-12, mid-pass, with 4.9 GB resident.

    The RUNBOOK and this module both used to say ``ollama_llama_server.exe``, and Ollama 0.40.18
    spawns ``llama-server.exe``. A check that knows only the old name reports a loaded model as
    cold, so the one link the owner most needs to see green is the one that lies.
    """
    fake_tools(
        monkeypatch,
        tasklist='"ollama.exe","5628","Console"\n"llama-server.exe","8472","Console"',
    )
    startup_shortcut.parent.mkdir(parents=True)
    startup_shortcut.write_bytes(b"\x00")

    rows = {row["name"]: row for row in startup._check_boot_links()}
    links = {link["step"]: link for link in startup.boot_inventory()}

    assert "llama-server.exe is running" in rows["model resident"]["detail"]
    assert links[4]["state"] == "warm"
    assert links[4]["how_to_see"] == 'tasklist /fi "imagename eq llama-server.exe"'


def test_model_process_names_whichever_build_is_resident():
    assert startup.model_process('"llama-server.exe","8472"') == "llama-server.exe"
    assert (
        startup.model_process('"ollama_llama_server.exe","2"')
        == "ollama_llama_server.exe"
    )
    assert startup.model_process('"ollama.exe","1","console"') == ""
    assert startup.model_process("") == ""


def test_backup_rows_age_the_newest_copy(settings):
    assert startup._check_backups(settings)[0]["verdict"] == "warn"
    assert "no backup folder" in startup._check_backups(settings)[0]["detail"]

    settings.backups_root.mkdir(parents=True)
    assert startup._check_backups(settings)[0]["verdict"] == "warn"
    assert "folder is empty" in startup._check_backups(settings)[0]["detail"]

    copy = settings.backups_root / "2026-12-12.db"
    copy.write_bytes(b"x")
    assert startup._check_backups(settings)[0]["verdict"] == "ok"

    old = time.time() - 40 * 3600
    os.utime(copy, (old, old))
    rows = startup._check_backups(settings)
    assert rows[0]["verdict"] == "warn"
    assert "restore.cmd ensure" in rows[0]["action"]
    assert "40.0 h old" in rows[0]["detail"]


def test_the_guard_check_installs_and_detaches_itself(tmp_path):
    rows = startup._check_guard(tmp_path)

    assert len(rows) == 1
    assert rows[0]["verdict"] in {"ok", "info"}
    assert rows[0]["detail"].startswith("console guard ")
    from lexbrief import console_guard

    assert console_guard.current() is None, "a readiness probe must not leave a handler attached"


def test_config_rows_point_at_the_interpreter_that_will_run_the_pass(settings):
    rows = startup._check_config(settings)

    assert rows[0]["name"] == "interpreter"
    assert sys.version.split()[0] in rows[0]["detail"]
    assert rows[1]["name"] == "venv"
    assert rows[1]["verdict"] in {"ok", "fail"}


def test_disk_rows_are_in_the_units_the_rest_of_the_report_uses(settings):
    rows = startup._check_disk(settings)

    assert rows[0]["verdict"] in {"ok", "warn"}
    assert "GB free" in rows[0]["detail"]


# ---------------------------------------------------------------------------
# the aggregate


def test_check_assembles_only_the_sections_asked_for(monkeypatch, settings):
    monkeypatch.setattr(startup, "_check_config", lambda s: [_row("ok", "interpreter", "fine")])
    monkeypatch.setattr(startup, "_check_ram", lambda s: [_row("warn", "memory", "low")])

    report = check(settings, include=["interpreter", "memory"])

    assert report["verdict"] == "warn"
    assert report["counts"]["warn"] == 1
    assert [row["name"] for row in report["rows"]] == ["interpreter", "memory"]
    # The offset form, not a ``Z``: these reports sit beside ``runs.started_at``, and a ``Z`` sorts
    # differently from ``+00:00`` for the same instant. See ``startup._stamp``.
    import re

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", report["checked_at"])


def test_an_unknown_section_and_a_raising_one_are_rows_not_tracebacks(monkeypatch, settings):
    def explode(_settings):
        raise RuntimeError("schtasks went away")

    monkeypatch.setattr(startup, "_check_config", explode)

    report = check(settings, include=["interpreter", "teleport"])

    assert report["verdict"] == "warn"
    assert report["counts"]["fail"] == 0
    by_name = {row["name"]: row for row in report["rows"]}
    assert by_name["interpreter"]["detail"] == "RuntimeError: schtasks went away"
    assert "no such check" in by_name["teleport"]["detail"]
    assert "memory" in by_name["teleport"]["detail"], "the message lists what is known"


def test_a_failing_section_drags_the_whole_verdict(monkeypatch, settings):
    monkeypatch.setattr(startup, "_check_config", lambda s: [_row("fail", "interpreter", "no venv")])
    monkeypatch.setattr(startup, "_check_ram", lambda s: [_row("ok", "memory", "fine")])

    assert check(settings, include=["interpreter", "memory"])["verdict"] == "fail"
    assert check(settings, include=["memory"])["verdict"] == "ok"


def test_rendering_puts_the_action_under_its_row_and_the_worst_first():
    report = {
        "checked_at": "2026-12-12T15:35:33Z",
        "verdict": "warn",
        "counts": {"ok": 1, "info": 0, "warn": 1, "fail": 1},
        "rows": [
            _row("ok", "database readable", "35 MB", action=""),
            _row("warn", "task session binding", "InteractiveToken", action="re-register as S4U"),
            _row("fail", "Ollama running now", "no ollama.exe", action="start Ollama"),
        ],
    }

    text = render_check(report)
    lines = text.splitlines()

    assert lines[0] == (
        "LexBrief boot check 2026-12-12T15:35:33Z — WARN (1 fail, 1 warn, 1 ok)"
    )
    assert [line.split()[0] for line in lines[1:]] == ["FAIL", "->", "WARN", "->", "OK"]
    assert "  -> start Ollama" in text


def test_render_path_walks_the_chain_and_flags_the_session(monkeypatch, startup_shortcut):
    fake_tools(
        monkeypatch,
        xml=TASK_XML % {"logon": "InteractiveToken", "overlap": "IgnoreNew"},
        listing=TASK_LISTING,
        tasklist='"ollama.exe","1","Console"',
    )
    startup_shortcut.parent.mkdir(parents=True)
    startup_shortcut.write_bytes(b"\x00")

    text = render_path()

    assert "1. Windows logon" in text
    assert "needs: " in text and "see:   " in text
    assert "LogonType=InteractiveToken RunLevel=LeastPrivilege overlap=IgnoreNew limit=PT0S" in text
    assert "last run 12/12/2026 20:04:54 result -1073741510 (0xC000013A)" in text
    assert "passes died mid-stage with 0xC000013A" in text
    assert "RUNBOOK §6.1" in text


# ---------------------------------------------------------------------------
# bench pieces


def test_time_command_reports_runs_and_exit_codes(tmp_path):
    row = startup._time_command(
        [sys.executable, "-c", "print('hi')"], env=dict(os.environ), repeat=2, sample_memory=False
    )

    assert row["command"] == "-c print('hi')"
    assert row["runs"] == 2
    assert row["seconds_fastest"] <= row["seconds_median"] <= row["seconds_slowest"]
    assert row["exit_codes"] == [0]
    assert row["last_line"] == "hi"
    assert row["free_mb_dropped_median"] is None, "sampling was turned off"


def test_a_failing_command_is_timed_not_swallowed():
    row = startup._time_command(
        [sys.executable, "-c", "raise SystemExit(3)"],
        env=dict(os.environ),
        repeat=1,
        sample_memory=False,
    )
    assert row["exit_codes"] == [3]


def test_in_process_cost_measures_one_import_and_survives_a_bad_one(tmp_path):
    good = startup.in_process_cost("import json")

    assert good["seconds"] >= 0
    assert "free_mb_dropped" in good
    assert good["working_set_mb"] is None or good["working_set_mb"] > 0
    assert "working_set_grew_mb" in good

    bad = startup.in_process_cost("import definitely_not_a_module")
    assert "error" in bad
    assert "ModuleNotFoundError" in bad["error"]


def test_a_copy_goes_through_the_backup_api_not_a_file_copy(tmp_path):
    from lexbrief.storage.repo import Repository, connect

    source = tmp_path / "live.db"
    repo = Repository(connect(source))
    repo.start_run("run-1", "run-journalist", "2026-12-12T14:00:00+00:00")
    repo.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    repo.conn.close()

    destination = tmp_path / "sandbox" / "copy.db"
    report = startup._make_copy(source, destination)

    assert report["seconds"] >= 0
    assert report["bytes"] == destination.stat().st_size > 0
    copy = sqlite3.connect(str(destination))
    try:
        assert copy.execute("SELECT status FROM runs").fetchone()[0] == "running"
    finally:
        copy.close()


def test_a_copy_replaces_a_stale_sandbox_file_but_not_a_neighbour(tmp_path):
    from lexbrief.storage.repo import connect

    source = tmp_path / "live.db"
    connect(source).close()
    destination = tmp_path / "sandbox" / "copy.db"
    destination.parent.mkdir()
    for junk in ("copy.db", "copy.db-wal", "copy.db-shm", "unrelated.db"):
        (destination.parent / junk).write_bytes(b"junk")

    startup._make_copy(source, destination)

    assert destination.stat().st_size > 4, "the stale 4-byte file was replaced, not reused"
    assert not (destination.parent / "copy.db-wal").exists()
    assert (destination.parent / "unrelated.db").read_bytes() == b"junk"


def test_database_cost_counts_only_tables_that_have_rows(tmp_path):
    from lexbrief.storage.repo import Repository, connect

    path = tmp_path / "lexbrief.db"
    repo = Repository(connect(path))
    repo.start_run("run-1", "run-journalist", "2026-12-12T14:00:00+00:00")
    repo.conn.close()

    report = startup.database_cost(path)

    assert report["quick_check"] == "ok"
    assert report["size_mb"] > 0
    assert report["tables_with_rows"]["runs"] == 1
    assert all(count > 0 for count in report["tables_with_rows"].values()), (
        "an empty table is not a cost and must not be listed"
    )
    opens = report["connect_and_query_seconds"]
    assert opens["fastest"] <= opens["median"]


def test_bench_structure_comes_from_the_measured_pieces(monkeypatch, settings, tmp_path):
    from lexbrief.storage.repo import connect

    settings.data_root.mkdir(parents=True, exist_ok=True)
    connect(settings.database_file).close()

    monkeypatch.setattr(startup, "_free_mb", lambda: 3000.0)
    monkeypatch.setattr(
        startup,
        "import_breakdown",
        lambda limit=12: [{"module": "requests", "cumulative_ms": 698.0}],
    )
    monkeypatch.setattr(
        startup,
        "_time_command",
        lambda argv, **kwargs: {
            "command": " ".join(argv[1:]),
            "runs": 1,
            "seconds_fastest": 0.5,
            "seconds_median": 0.5,
            "seconds_slowest": 0.5,
            "free_mb_dropped_median": 12.0,
            "exit_codes": [0],
            "last_line": "",
        },
    )
    monkeypatch.setattr(
        startup, "in_process_cost", lambda statement: {"seconds": 0.1, "error": ""}
    )
    taken = []

    def copy(source, destination):
        taken.append((str(source), str(destination)))
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(b"1234")
        return {"seconds": 0.3, "bytes": 4}

    monkeypatch.setattr(startup, "_make_copy", copy)
    monkeypatch.setattr(
        startup,
        "database_cost",
        lambda path: {
            "size_mb": 0.0,
            "connect_and_query_seconds": {"fastest": 0.1, "median": 0.1},
            "quick_check_seconds": 0.2,
            "quick_check": "ok",
            "tables_with_rows": {},
        },
    )
    panel_calls = []

    def boot(port=8794, *, database=None):
        panel_calls.append(database)
        return {"boot_seconds": 1.4, "request_ms_median": 8.0, "request_ms_slowest": 20.0, "port": port}

    monkeypatch.setattr(startup, "panel_boot", boot)

    report = startup.bench(settings, repeat=1, sandbox=tmp_path / "sandbox")

    assert taken[0][0] == str(settings.database_file)
    assert list(report["commands"]) == [label for label, _argv, _times in startup.COMMANDS]
    assert list(report["in_process"]) == [
        "import lexbrief",
        "import lexbrief.admin.panel",
        "import requests",
        "import lexbrief.orchestrator",
        "import bs4",
    ]
    assert {"hostname", "total_mb", "free_mb_before", "cpus"} <= set(report["host"])
    assert report["host"]["cpus"] == os.cpu_count()
    assert panel_calls == [tmp_path / "sandbox" / "data" / "lexbrief.db"]
    assert report["panel"]["boot_seconds"] == 1.4
    assert report["copy"]["bytes"] == 4
    assert report["disk_free_mb"] > 0


def test_panel_boot_brings_its_own_admin_to_the_sandbox(tmp_path, monkeypatch):
    """The probe has to make the panel startable, and it must not borrow the live credential to do it.

    ``serve()`` exits when ``admin.json`` is missing, so the first run of this probe in production spent
    its entire 30-second deadline on a port whose listener had already died, and wrote
    ``boot_seconds: null``. The sandbox therefore gets a random-password admin of its own. ``serve`` is
    replaced with a plain HTTP listener so the timing path runs without importing Flask's dev server.
    """
    import socket
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from lexbrief.admin import auth

    served: dict[str, object] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the handler name http.server expects
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"login")

        def log_message(self, *args):
            pass

    def fake_serve(panel_settings, *, port=None):
        served["credentials"] = auth.load_credentials(panel_settings)
        served["admin_root"] = Path(panel_settings.admin_root)
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        served["server"] = server
        server.serve_forever()

    monkeypatch.setattr("lexbrief.admin.panel.serve", fake_serve)

    live_root = tmp_path / "live" / "admin"
    live_root.mkdir(parents=True)
    live_file = live_root / "admin.json"
    live_text = json.dumps(
        {"admin_id": "owner", "password_hash": "pbkdf2_sha256$1$salt$keepme"}
    )
    live_file.write_text(live_text, encoding="utf-8")

    database = tmp_path / "sandbox" / "data" / "lexbrief.db"
    database.parent.mkdir(parents=True)
    database.write_bytes(b"")

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()

    saved = {
        key: os.environ.get(key)
        for key in (
            "LEXBRIEF_DATA_ROOT",
            "LEXBRIEF_DB_FILE",
            "LEXBRIEF_ADMIN_ROOT",
            "LEXBRIEF_DEPLOY_MODE",
        )
    }
    try:
        row = startup.panel_boot(port=port, database=database)
    finally:
        server = served.get("server")
        if server is not None:
            server.shutdown()
            server.server_close()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    assert served["credentials"] is not None, "serve() would have exited: no admin in the sandbox"
    assert served["credentials"]["admin_id"] == "bench"
    assert served["admin_root"] == tmp_path / "sandbox" / "data" / "admin"
    assert served["admin_root"] != live_root
    assert live_file.read_text(encoding="utf-8") == live_text, "the live credential file was touched"
    assert row["boot_seconds"] is not None and row["error"] == ""
    assert row["request_ms_median"] is not None and row["port"] == port


def test_panel_boot_refuses_without_a_sandbox_copy(tmp_path, monkeypatch):
    """A direct call must not fall back to the live ``data`` root.

    Before this guard, ``panel_boot(database=None)`` pointed ``LEXBRIEF_DATA_ROOT`` at
    ``PROJECT_ROOT / "data"``, so on a machine whose live ``admin.json`` was missing it would create a
    ``bench`` admin inside the real tree and start a panel against the production database — in the one
    function whose docstring says it cannot touch either.
    """
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()

    live_data = tmp_path / "repo" / "data"
    monkeypatch.setattr(startup, "PROJECT_ROOT", tmp_path / "repo")
    saved = {
        key: os.environ.get(key)
        for key in (
            "LEXBRIEF_DATA_ROOT",
            "LEXBRIEF_DB_FILE",
            "LEXBRIEF_ADMIN_ROOT",
            "LEXBRIEF_DEPLOY_MODE",
        )
    }
    try:
        row = startup.panel_boot(port=port)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    assert row["boot_seconds"] is None
    assert row["error"].startswith("refused:")
    assert row["request_ms_median"] is None and row["request_ms_slowest"] is None
    assert row["port"] == port
    assert not live_data.exists(), "panel_boot created the live data root it was meant to avoid"
    listener = socket.socket()
    try:
        assert listener.connect_ex(("127.0.0.1", port)) != 0, "something is listening on the probe port"
    finally:
        listener.close()
    for key, value in saved.items():
        assert os.environ.get(key) == value, f"{key} was rewritten by a call that refused to run"


def test_bench_without_a_live_database_still_runs(monkeypatch, settings, tmp_path):
    monkeypatch.setattr(startup, "_free_mb", lambda: None)
    monkeypatch.setattr(startup, "import_breakdown", lambda limit=12: [])
    monkeypatch.setattr(
        startup,
        "_time_command",
        lambda argv, **kwargs: {
            "command": "x",
            "runs": 1,
            "seconds_fastest": 0.1,
            "seconds_median": 0.1,
            "seconds_slowest": 0.1,
            "free_mb_dropped_median": None,
            "exit_codes": [0],
            "last_line": "",
        },
    )
    monkeypatch.setattr(startup, "in_process_cost", lambda statement: {"error": "skipped"})

    report = startup.bench(settings, repeat=1, sandbox=tmp_path / "sandbox", with_panel=False)

    assert report["copy"] == {}
    assert report["database"] == {}, "no copy, so no numbers to report"
    assert report["panel"] == {}


def test_render_bench_prints_host_names_and_both_error_shapes():
    report = {
        "measured_at": "2026-12-12T15:00:00Z",
        "host": {
            "hostname": "LATITUDE",
            "machine": "AMD64",
            "total_mb": 8073.1,
            "free_mb_before": 3787.4,
            "free_mb_after": 3500.0,
            "cpus": 4,
        },
        "copy": {"seconds": 0.305, "bytes": 37105664},
        "commands": {
            "import lexbrief.orchestrator": {
                "seconds_fastest": 1.44,
                "seconds_median": 1.57,
                "seconds_slowest": 1.76,
                "free_mb_dropped_median": 22.0,
                "exit_codes": [0],
            }
        },
        "in_process": {
            "import bs4": {"seconds": 0.3, "free_mb_before": 3000, "free_mb_after": 2990,
                           "working_set_mb": 44.0, "working_set_grew_mb": 12.0},
            "import requests": {"error": "OSError: no module"},
        },
        "import_breakdown": [{"module": "requests", "cumulative_ms": 698.0}],
        "database": {
            "size_mb": 35.4,
            "connect_and_query_seconds": {"fastest": 0.05, "median": 0.06},
            "quick_check_seconds": 0.4,
            "quick_check": "ok",
            "tables_with_rows": {"runs": 30},
        },
        "panel": {"boot_seconds": 1.7, "port": 8794, "request_ms_median": 9.0,
                  "request_ms_slowest": 30.0},
        "disk_free_mb": 165255.7,
    }

    text = render_bench(report)

    assert "on LATITUDE (AMD64)" in text
    assert "8073.1 MB total, 3787.4 MB free before, 3500.0 MB after" in text
    assert "copy taken through the backup API: 0.305 s for 35.4 MB" in text
    assert "1.44 /   1.57 /   1.76 s" in text
    assert "-22.0 MB  rc=0" in text
    assert "import requests" in text and "OSError: no module" in text
    assert "698.0 ms" in text
    assert "quick_check 0.4 s (ok), 1 tables with rows" in text
    assert "process-start to first byte on /login" in text
    assert "median 9.0 ms / slowest 30.0 ms" in text

    no_panel = dict(report, panel={"boot_seconds": None, "error": "ConnectionRefusedError", "port": 8794})
    assert "did not answer — ConnectionRefusedError" in render_bench(no_panel)
    empty = {
        "measured_at": "x",
        "host": {"hostname": "LATITUDE", "machine": "AMD64", "total_mb": None,
                 "free_mb_before": None, "free_mb_after": None, "cpus": None},
        "copy": {"error": "sqlite3.DatabaseError"},
        "commands": {},
        "in_process": {},
        "import_breakdown": [],
        "database": {},
        "panel": {},
        "disk_free_mb": 1.0,
    }
    lines = render_bench(empty).splitlines()
    assert len(lines) == 3, "no copy, no timings, no database section, no panel line"
    assert lines[1].startswith("  cold starts") and lines[2].startswith("  what each import costs")


# ---------------------------------------------------------------------------
# the command line


@pytest.fixture
def fake_settings(monkeypatch, settings):
    """``main`` builds its Settings inside the call, so patch the class it imports."""
    from lexbrief.config import Settings as RealSettings

    monkeypatch.setattr(RealSettings, "from_env", staticmethod(lambda: settings))
    return settings


@pytest.fixture
def startup_shortcut(monkeypatch, tmp_path):
    """Point the autostart probe at a file the test controls; present means the .lnk exists."""
    shortcut = tmp_path / "Startup" / "Ollama.lnk"
    monkeypatch.setattr(startup, "OLLAMA_STARTUP_SHORTCUT", shortcut)
    return shortcut


def test_parser_defaults_and_exit_codes(fake_settings, monkeypatch, capsys):
    args = build_parser().parse_args(["check"])
    assert (args.verb, args.only, args.json) == ("check", None, False)
    args = build_parser().parse_args(["bench", "--repeat", "1", "--no-panel", "--json"])
    assert (args.verb, args.repeat, args.no_panel, args.json) == ("bench", 1, True, True)

    empty = {
        "verdict": "ok",
        "rows": [],
        "counts": {"ok": 0, "info": 0, "warn": 0, "fail": 0},
        "checked_at": "2026-12-12T15:35:33Z",
    }
    monkeypatch.setattr(startup, "check", lambda s, include=None: empty)
    assert main(["check"]) == EXIT_OK
    monkeypatch.setattr(startup, "check", lambda s, include=None: dict(empty, verdict="warn"))
    assert main(["check"]) == EXIT_ATTENTION
    monkeypatch.setattr(startup, "check", lambda s, include=None: dict(empty, verdict="info"))
    assert main(["check"]) == EXIT_OK, "an informational finding is not a reason to alarm"
    assert "LexBrief boot check" in capsys.readouterr().out


def test_check_json_output_is_the_report_and_the_subset_is_honoured(fake_settings, monkeypatch, capsys):
    report = {
        "checked_at": "x",
        "verdict": "warn",
        "counts": {"ok": 0, "info": 0, "warn": 0, "fail": 0},
        "rows": [],
    }
    seen: dict = {}

    def fake_check(s, include=None):
        seen["include"] = include
        return report

    monkeypatch.setattr(startup, "check", fake_check)
    monkeypatch.setattr(startup, "render_check", lambda r: "should not be used")

    assert main(["check", "--json", "--only", "locks, memory "]) == EXIT_ATTENTION
    assert seen["include"] == ["locks", "memory"], "--only is a list, with the spaces taken out"
    assert json.loads(capsys.readouterr().out) == report


def test_unknown_verb_asks_for_one_and_path_prints_the_chain(fake_settings, monkeypatch, capsys):
    monkeypatch.setattr(startup, "render_path", lambda: "1. Windows logon")
    monkeypatch.setattr(startup, "boot_inventory", lambda: [])

    assert main(["path"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == "1. Windows logon"
    for argv in (["nonsense"], []):
        with pytest.raises(SystemExit) as excinfo:
            main(argv)
        assert excinfo.value.code == EXIT_USAGE, "a wrong or missing verb is a usage error, not a guess"


def test_bench_verb_returns_ok_even_when_the_machine_looks_slow(fake_settings, monkeypatch, capsys):
    monkeypatch.setattr(
        startup, "bench", lambda s, repeat=3, sandbox=None, with_panel=True: {"note": "measured"}
    )
    monkeypatch.setattr(startup, "render_bench", lambda report: "numbers")

    assert main(["bench", "--repeat", "9", "--no-panel"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == "numbers"


def test_the_module_is_runnable_as_a_script(tmp_path):
    root = Path(startup.__file__).resolve().parents[1]
    env = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(root),
        "LEXBRIEF_DATA_ROOT": str(tmp_path / "data"),
        "LEXBRIEF_DEPLOY_MODE": "none",
        "PATH": os.environ["PATH"],
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "C:\\Windows")

    proc = subprocess.run(
        [sys.executable, "-m", "lexbrief.startup", "path"],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )

    assert proc.returncode in (0, 1), proc.stderr
    assert "boot path" in proc.stdout
    assert "Windows logon" in proc.stdout


def test_the_launcher_scripts_exist_and_point_at_the_module():
    root = Path(startup.__file__).resolve().parents[1]
    wrapper = (root / "scripts" / "startup.py").read_text(encoding="utf-8")
    batch = (root / "scripts" / "startup.cmd").read_text(encoding="utf-8")

    assert "from lexbrief.startup import main" in wrapper
    assert "startup" in batch and "python" in batch.lower()
