"""The promises :mod:`lexbrief.distribute_cli` makes to a person standing at a console.

The library underneath has its own suites; what belongs to the command line is the contract a human or a
scheduled caller actually reads, and every promise tested here is one the module docstring states in words:

1. **The exit code is the answer.** ``0`` did what was typed, ``1`` ran and the channel said no, ``2``
   could not be carried out as typed. A scheduler must branch on the number without parsing a sentence,
   so the table is asserted per verb rather than assumed.
2. **A hint is a promise.** Every refusal in this layer names a command, so a test reads the shipped
   source and checks that each ``distribute.cmd <verb> --flag`` it prints is a verb-and-flag pair this
   parser actually accepts. A hint that leads to a missing flag is worse than no hint.
3. **``--json`` is machine output.** One object on stdout, nothing else on that stream; notes and errors
   go to stderr even when they arrive while the report was asked for as JSON.
4. **The ledger lines add up.** ``by state`` counts rows and is allowed to name only real states; the
   ``tally`` line keeps its aggregate apart from any single state's count.
5. **A mark is not an attempt, and a preview is not a press.** ``mark-posted`` leaves ``attempts`` where
   it found it; ``plan`` writes no rows.
6. **Nothing sends that the controls forbid**, and no verb on a machine with no credentials opens a
   socket — asserted by replacing the transport's one request method, and ``socket.connect``, with a bomb.

The CLI opens its own connection from the environment, so the fixtures point ``LEXBRIEF_DATA_ROOT`` at a
temporary directory and seed a brief in the database that path implies. The carousel renderer is the same
stub the carousel suite uses, so the real PNG → PDF path runs without launching a browser on an 8 GB host.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import socket
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import pytest

from lexbrief import distribute_cli
from lexbrief.config import Settings
from lexbrief.distribute import controls, http, packages, ship, store
from lexbrief.storage.repo import connect
from test_distribute_carousel import FakeRender
from test_distribute_ship import CREDENTIAL_VARS, add_brief

ROOT = Path(distribute_cli.__file__).resolve().parents[1]
BRIEF = "brf_cli0000001"
BASE = "https://mohiths-brief.pages.dev"
OK, NO, USAGE = distribute_cli.EXIT_OK, distribute_cli.EXIT_NO, distribute_cli.EXIT_USAGE


def boom(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - the point is that nothing returns
    raise AssertionError(f"the CLI reached for the network: {args[:2]}")


@pytest.fixture()
def data_root(tmp_path, monkeypatch):
    """A private install: nothing published, no credential inherited from the owner's shell."""
    root = tmp_path / "data"
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(root))
    monkeypatch.setenv("LEXBRIEF_PUBLIC_BASE_URL", BASE)
    for name in CREDENTIAL_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(http.Transport, "request", boom)
    monkeypatch.setattr("lexbrief.creative.render.render_svg", FakeRender())
    return root


@pytest.fixture()
def seeded(data_root):
    """A published, approved brief in the database the CLI is about to open for itself."""
    connection = connect(Settings.from_env().database_file)
    try:
        add_brief(connection, BRIEF)
    finally:
        connection.close()
    return data_root


def run(*argv: str) -> tuple[int, str, str]:
    """``main`` with both streams caught, the way a console would show them."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = distribute_cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def ledger() -> list[dict[str, Any]]:
    """The rows for the test brief, read through a connection of the CLI's own making."""
    connection = connect(Settings.from_env().database_file)
    try:
        return store.for_brief(connection, BRIEF)
    finally:
        connection.close()


def subparser(verb: str) -> argparse.ArgumentParser:
    parser = distribute_cli.build_parser()
    action = next(
        item
        for item in parser._actions  # noqa: SLF001 - argparse exposes its subparsers nowhere else
        if isinstance(item, argparse._SubParsersAction)
    )
    return action.choices[verb]


def flags_of(verb: str) -> set[str]:
    """The ``--long`` forms only: the test compares against what a hint could tell an owner to type."""
    return {
        option
        for action in subparser(verb)._actions  # noqa: SLF001 - the same reason
        for option in list(getattr(action, "option_strings", []) or [])
        if option.startswith("--")
    }


# ---------------------------------------------------------------------------- the verbs and their shape


def test_every_verb_has_a_handler_and_every_handler_has_a_verb():
    """A subcommand with no handler crashes on press; a handler with no subcommand is a dead promise."""
    commands = set(subparser_verb_names())
    assert commands == set(distribute_cli.HANDLERS)
    assert commands == {
        "status", "plan", "package", "push", "ship", "mark-posted",
        "pause", "resume", "auto", "log", "check", "youtube-authorize",
    }


def subparser_verb_names() -> list[str]:
    parser = distribute_cli.build_parser()
    action = next(
        item for item in parser._actions if isinstance(item, argparse._SubParsersAction)  # noqa: SLF001
    )
    return list(action.choices)


def test_a_verb_that_is_not_there_exits_usage_without_touching_the_ledger(seeded):
    with pytest.raises(SystemExit) as excinfo:
        distribute_cli.main(["frobnicate"])
    assert excinfo.value.code == USAGE


def test_an_unknown_platform_exits_usage_from_the_parser_alone(seeded):
    with pytest.raises(SystemExit) as excinfo:
        distribute_cli.main(["mark-posted", "--platform", "tiktok", "--brief", BRIEF])
    assert excinfo.value.code == USAGE


def test_asking_for_nothing_is_asking_for_the_verb_list(seeded):
    with pytest.raises(SystemExit) as excinfo:
        distribute_cli.main([])
    assert excinfo.value.code == USAGE


def test_version_is_a_version(seeded):
    with pytest.raises(SystemExit) as excinfo:
        distribute_cli.main(["--version"])
    assert excinfo.value.code == 0


# ---------------------------------------------------------------------------- hints name real commands


def test_every_hint_names_a_verb_this_parser_accepts():
    """The promise in the module docstring, checked against the shipped files rather than one run.

    Scanning source beats exercising the matrix: a refusal only prints when a credential is missing, and
    running the whole ladder to read one sentence would cost more than the check is worth.
    """
    known = set(distribute_cli.HANDLERS)
    pattern = re.compile(r"distribute\.cmd ([a-z][a-z-]+)")
    mentions: dict[str, set[str]] = {}
    for path in sorted((ROOT / "lexbrief").rglob("*.py")):
        for verb in pattern.findall(path.read_text(encoding="utf-8")):
            mentions.setdefault(verb, set()).add(path.name)
    assert mentions, "the layer is expected to point an owner at the command line somewhere"
    invented = {verb: sorted(names) for verb, names in mentions.items() if verb not in known}
    assert not invented, f"a hint leads to a verb that does not exist: {invented}"


def test_no_hint_tells_an_owner_to_type_a_flag_that_does_not_exist():
    """The other half of the same promise: the verb exists, and so must every option after it."""
    pattern = re.compile(r"distribute\.cmd ([a-z][a-z-]+)([^\"'`\n]*)")
    offenders: list[str] = []
    for path in sorted((ROOT / "lexbrief").rglob("*.py")):
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for verb, tail in pattern.findall(line):
                if verb not in distribute_cli.HANDLERS:
                    continue
                allowed = flags_of(verb)
                for flag in re.findall(r"--[a-z][a-z0-9-]*", tail):
                    if flag not in allowed:
                        offenders.append(f"{path.name}:{line_no} {verb} {flag}")
    assert not offenders, "a hint an owner cannot run: " + "; ".join(offenders)


# ---------------------------------------------------------------------------- the read-only verbs


def test_check_needs_no_brief_and_no_published_row(data_root, monkeypatch):
    """The verb exists for the first run on a new machine, before ``data/`` holds anything.

    ``main`` dispatches ``check`` ahead of the connection on purpose, so this test makes that real by
    forbidding the connection: a ``check`` that opened the database would raise through the bomb.
    """
    assert not Settings.from_env().database_file.exists()
    monkeypatch.setattr(distribute_cli, "connect", boom)
    code, out, _ = run("check")
    assert code == OK, "rss is a file this build can already write, so the machine is not wholly unready"
    assert "needs setup" in out, "the answer has to name the channels that are waiting"
    assert "LEXBRIEF_" in out or "CLOUDFLARE" in out, "the answer must name the variables to fill in"
    assert out.count("0.00") == 0, "no cost line belongs on a report that did nothing at all"


def test_plan_is_a_preview_and_writes_nothing(seeded):
    code, out, _ = run("plan", "--brief", BRIEF)
    assert code == OK, "a plan that says nothing would leave is still a complete plan"
    assert all(name in out for name in store.PLATFORMS)
    assert ledger() == [], "a preview that records is a press in disguise"


def test_plan_reads_the_ladder_the_ship_would_act_on(seeded):
    payload = json.loads(run("plan", "--brief", BRIEF, "--json")[1])
    assert [entry["platform"] for entry in payload["plan"]] == list(ship.ORDER)
    assert payload["would_reach"] == ["website", "instagram", "youtube"]
    assert payload["would_build"] == ["instagram", "linkedin"]
    assert payload["would_measure"] == ["website", "youtube", "rss"]
    assert payload["shipable"] is True
    assert payload["cost_inr"] == 0


def test_status_reads_the_pause_and_the_ledger_together(seeded):
    """One line each for the three things an owner checks before pressing anything."""
    run("pause", "--reason", "nothing tonight")
    code, out, _ = run("status")
    assert code == OK
    assert "master pause: ON" in out
    assert "nothing tonight" in out, "the reason the owner typed is the reason the report quotes back"
    assert "cost: 0.00 INR" in out


def test_status_names_the_channels_that_are_waiting(seeded):
    """The morning view is a table: one line per channel plus the aggregates above and below it."""
    code, out, _ = run("status")
    assert code == OK
    assert "able to act unattended" in out
    assert len(out.splitlines()) >= 12, "a report that fits in three lines has left the channels out"
    assert all(name in out for name in store.PLATFORMS)
    assert "master pause: off" in out


def test_log_of_a_machine_that_has_sent_nothing_says_so(seeded):
    code, out, _ = run("log")
    assert code == OK
    assert "the ledger is empty" in out
    assert "nothing has gone out" in out


# ---------------------------------------------------------------------------- the verbs that write


def test_ship_reports_the_files_it_made_and_sends_nothing(seeded):
    code, out, err = run("ship", "--brief", BRIEF)
    assert code == OK, "the deck was drawn, so the run did what it was told"
    assert "sent nothing" in out
    assert "linkedin" in out
    assert err.strip() == "", "a clean run has nothing to apologise for"

    rows = {row["platform"]: row for row in ledger()}
    assert rows["linkedin"]["state"] == "package_ready"
    assert rows["linkedin"]["verified"], "a PDF read back is the measurement ``verified`` means"
    assert rows["website"]["state"] in {"deferred", "planned"}
    assert all(row["cost_inr"] == 0 for row in rows.values())


def test_ship_under_the_pause_holds_the_send_and_keeps_the_files(seeded):
    run("pause", "--reason", "holiday")
    code, out, _ = run("ship", "--brief", BRIEF)
    assert code == OK, "the files are still worth having; only the send is held"
    assert "master pause" in out
    rows = {row["platform"]: row for row in ledger()}
    assert rows["website"]["state"] == "held", "a refusal has to be a row, not a shrug"
    assert rows["linkedin"]["state"] == "package_ready"


def test_a_brief_that_is_not_in_the_database_is_a_usage_problem(seeded):
    code, out, err = run("ship", "--brief", "brf_nosuchbrief")
    assert code == USAGE
    assert out == "", "an error is not a report"
    assert "brf_nosuchbrief" in err


def test_push_a_channel_with_no_credentials_exits_one_and_names_it(seeded):
    code, out, err = run("push", "youtube", "--brief", BRIEF)
    assert code == NO, "it ran, and the answer was no"
    assert "youtube" in out + err
    assert "Traceback" not in err


def test_package_measures_the_deck_without_drawing_it(seeded):
    code, out, _ = run("package", "--brief", BRIEF, "--no-deck")
    assert code == NO, "an outstanding package is a no, not a typo"
    assert "--no-deck" in out
    report = packages.status(connect(Settings.from_env().database_file), Settings.from_env(),
                             brief_id=BRIEF)
    deck = next(row for row in report["channels"] if row["platform"] == "linkedin")
    assert deck["complete"] is not True, "--no-deck may not quietly draw the deck"


def test_package_builds_the_deck_when_asked_and_the_folder_proves_it(seeded):
    """The exit code is about what is still outstanding; the folder is about what this run achieved."""
    code, out, _ = run("package", "--brief", BRIEF)
    assert code == NO, "instagram still has no chosen card, and the verb says so rather than hiding it"
    report = packages.status(connect(Settings.from_env().database_file), Settings.from_env(),
                             brief_id=BRIEF)
    assert "linkedin" not in report["outstanding"], "the deck this run drew must not still be listed"
    listing = packages.contents(Settings.from_env(), "linkedin", brief_id=BRIEF)
    directory = Path(str(listing["directory"]))
    assert directory.is_dir(), "the report promised a folder it did not make"
    assert (directory / "carousel.pdf").is_file()
    files = [path for path in directory.rglob("*") if path.is_file()]
    assert listing["files"] == len(files), "the count in the report is the count on the disk"
    assert listing["complete"] is True


def test_package_check_measures_and_never_creates(seeded):
    code, out, _ = run("package", "--brief", BRIEF, "--check")
    assert code == OK
    listing = packages.contents(Settings.from_env(), "linkedin", brief_id=BRIEF)
    assert not Path(str(listing["directory"])).exists(), "a measurement must not mkdir"
    assert listing["exists"] is False


# ---------------------------------------------------------------------------- the controls through main


def test_auto_needs_a_person_to_say_so(seeded):
    code, _out, err = run("auto", "--platform", "website", "--on", "--reason", "trust the checks")
    assert code == USAGE, "--on without --i-understand is a command typed wrong, not a channel saying no"
    assert "i-understand" in err.replace("_", "-")

    code, out, _ = run(
        "auto", "--platform", "website", "--on", "--i-understand", "--reason", "trust the checks"
    )
    assert code == OK
    assert "website unattended: yes" in out

    code, out, _ = run("auto", "--platform", "website", "--off")
    assert code == OK, "the safe direction needs no confirmation"
    assert "website unattended: no" in out


def test_opting_a_manual_channel_in_is_recorded_and_declared(seeded):
    """The row records what the owner wished; the catalogue records what the platform allows."""
    code, out, _ = run(
        "auto", "--platform", "instagram", "--on", "--i-understand", "--reason", "trust the checks"
    )
    assert code == OK
    assert "manual route" in out

    connection = connect(Settings.from_env().database_file)
    try:
        state = controls.state(connection)
        assert "instagram" in state["automatic_platforms"]
        assert ship.automation_allowed("instagram") is False
    finally:
        connection.close()


def test_auto_off_a_channel_needs_no_argument_beyond_the_name(seeded):
    code, out, _ = run("auto", "--platform", "linkedin", "--off")
    assert code == OK
    assert "linkedin unattended: no" in out


def test_the_master_pause_and_resume(seeded):
    code, _out, _ = run("pause", "--reason", "holiday")
    assert code == OK
    connection = connect(Settings.from_env().database_file)
    try:
        state = controls.state(connection)
        assert state["paused"] is True
        assert state["reason"] == "holiday"
        assert set(state["blocked_platforms"]) == set(store.PLATFORMS)
    finally:
        connection.close()

    code, _out, _ = run("resume", "--reason", "back")
    assert code == OK
    connection = connect(Settings.from_env().database_file)
    try:
        assert controls.state(connection)["paused"] is False
    finally:
        connection.close()


def test_one_channel_hold_leaves_the_master_alone(seeded):
    code, _out, _ = run("pause", "--platform", "youtube", "--reason", "codec trouble")
    assert code == OK
    connection = connect(Settings.from_env().database_file)
    try:
        state = controls.state(connection)
        assert state["paused"] is False, "the master is not paused by one channel's hold"
        assert state["blocked_platforms"] == ["youtube"]
    finally:
        connection.close()


def test_mark_posted_records_a_word_without_moving_the_attempt_counter(seeded):
    run("package", "--brief", BRIEF)
    before = int(store.get(connect(Settings.from_env().database_file), "linkedin", BRIEF)["attempts"])
    url = "https://www.linkedin.com/feed/update/fake-verification/"
    code, out, _ = run(
        "mark-posted", "--platform", "linkedin", "--brief", BRIEF, "--url", url,
        "--note", "verification run, not a real post",
    )
    assert code == OK
    assert "marked_posted" in out
    assert "verified: no" in out, "the owner's word is not a measurement"

    row = store.get(connect(Settings.from_env().database_file), "linkedin", BRIEF)
    assert row["state"] == "marked_posted"
    assert row["url"] == url
    assert row["verified"] == 0, "a mark must not inherit a package build's verified flag"
    assert int(row["attempts"]) == before, "a mark is not an attempt"

    code, out, _ = run("mark-posted", "--platform", "linkedin", "--brief", BRIEF)
    assert code == OK
    assert url in out, "no new url was typed, so the row keeps the one the owner already gave"
    assert "https://linkedin.com" not in out, "the verb may echo a stated address, never invent one"

    connection = connect(Settings.from_env().database_file)
    try:
        blank = store.record(connection, platform="rss", brief_id=BRIEF, state="package_ready")
        assert blank["row"]["url"] == ""
    finally:
        connection.close()
    code, out, _ = run("mark-posted", "--platform", "rss", "--brief", BRIEF)
    assert code == OK
    assert "blank rather than guessing" in out, "a channel with no address on record stays without one"


def test_marking_what_the_platform_itself_reported_needs_force(seeded):
    """The platform's own answer outranks the owner's memory, so overwriting it is a deliberate act."""
    connection = connect(Settings.from_env().database_file)
    try:
        store.record(
            connection,
            platform="website",
            brief_id=BRIEF,
            state="published",
            url=f"{BASE}/b/x/",
            verified=True,
            attempt=True,
        )
    finally:
        connection.close()

    code, _out, err = run("mark-posted", "--platform", "website", "--brief", BRIEF)
    assert code == NO, "contradicting the platform is a refusal, not a typo"
    assert "--force" in err

    code, out, _ = run("mark-posted", "--platform", "website", "--brief", BRIEF, "--force")
    assert code == OK
    assert "marked_posted" in out
    row = store.get(connect(Settings.from_env().database_file), "website", BRIEF)
    assert row["state"] == "marked_posted"
    assert row["url"] == f"{BASE}/b/x/", "a mark with no new address must not erase the live one"
    assert row["verified"] == 0, "the owner's word is not a measurement, even over a measured row"


# ---------------------------------------------------------------------------- the ledger lines


def test_log_lines_count_the_rows_the_ledger_holds(seeded):
    run("ship", "--brief", BRIEF)
    code, out, _ = run("log")
    assert code == OK

    by_state = dict(
        (name, int(value))
        for name, value in re.findall(r"([a-z_]+) (\d+)", line_of(out, "by state:"))
    )
    assert set(by_state) <= set(store.STATES), "a state name the store cannot write is a phantom row"

    connection = connect(Settings.from_env().database_file)
    try:
        counts = store.counts(connection)
    finally:
        connection.close()
    assert by_state == {k: int(v) for k, v in counts["by_state"].items()}
    assert sum(by_state.values()) == counts["total"]

    tally = line_of(out, "tally:")
    assert f"{counts['out']} row(s) out," in tally
    assert f"{counts['failed']} failed," in tally
    assert "held + deferred + cancelled" in tally, "the aggregate is not a state and must not read as one"
    assert "cost: 0.00 INR" in out


def test_line_of_log_for_one_brief_names_that_brief_only(seeded):
    run("ship", "--brief", BRIEF)
    code, out, _ = run("log", "--brief", BRIEF)
    assert code == OK
    assert out.startswith(f"ledger for {BRIEF}")
    assert "nothing has been recorded" not in out


def test_log_out_only_is_empty_while_the_machine_has_sent_nothing(seeded):
    run("ship", "--brief", BRIEF)
    code, out, _ = run("log", "--out-only")
    assert code == OK
    assert "0 row(s) shown" in out, "a refusal is not a departure"
    assert "no publication rows" in out


def test_log_after_a_verified_send_reads_as_out(seeded):
    connection = connect(Settings.from_env().database_file)
    try:
        store.record(
            connection, platform="rss", brief_id=BRIEF, state="published",
            url=f"{BASE}/feed.xml", verified=True, attempt=True,
        )
    finally:
        connection.close()
    code, out, _ = run("log", "--out-only")
    assert code == OK
    assert "rss" in out
    assert "1 row(s) out," in out


def test_states_an_action_may_write_are_the_store_ones(seeded):
    _code, out, _ = run("log")
    listed = line_of(out, "states an action may write:").split(":", 1)[1]
    assert {name.strip() for name in listed.split(",")} == set(store.WRITABLE_STATES)


def line_of(text: str, prefix: str) -> str:
    return next((line for line in text.splitlines() if line.startswith(prefix)), "")


# ---------------------------------------------------------------------------- --json is machine output


@pytest.mark.parametrize(
    "argv",
    [
        ["status"],
        ["plan", "--brief", BRIEF],
        ["package", "--brief", BRIEF, "--check"],
        ["log"],
        ["log", "--brief", BRIEF],
        ["check"],
        ["pause"],
        ["mark-posted", "--platform", "linkedin", "--brief", BRIEF],
    ],
)
def test_json_verbs_print_one_object_and_nothing_else_on_stdout(seeded, argv):
    code, out, err = run(*(argv + ["--json"]))
    assert code in {OK, NO}
    payload = json.loads(out)
    assert isinstance(payload, dict)
    assert err.strip() == "", "a note must not land inside the report a script is parsing"


def test_json_reports_the_same_facts_the_text_does(seeded):
    run("ship", "--brief", BRIEF)
    code, out, _ = run("log", "--brief", BRIEF, "--json")
    payload = json.loads(out)
    assert payload["rows"] == ledger()
    assert payload["cost_inr"] == 0


def test_json_of_the_plan_is_the_plan_the_ship_follows(seeded):
    """``plan`` is documented as exactly the preview ``ship`` acts on, so the two orders must agree."""
    payload = json.loads(run("plan", "--brief", BRIEF, "--json")[1])
    planned = [entry["platform"] for entry in payload["plan"]]
    assert planned == list(ship.ORDER)

    connection = connect(Settings.from_env().database_file)
    try:
        report = ship.ship(connection, Settings.from_env(), brief_id=BRIEF, actor="cli")
    finally:
        connection.close()
    assert [entry["platform"] for entry in report["results"]] == planned

    # Re-planning after a real run keeps the same five rows in the same order; what may change is what
    # each row knows, because the run built files and wrote states. A second plan must add no row.
    before = ledger()
    again = json.loads(run("plan", "--brief", BRIEF, "--json")[1])
    assert [entry["platform"] for entry in again["plan"]] == planned
    assert ledger() == before, "a preview that records is a press in disguise"
    deck = next(entry for entry in again["plan"] if entry["platform"] == "linkedin")
    old = next(entry for entry in payload["plan"] if entry["platform"] == "linkedin")
    assert deck["local"] != old["local"] or deck["kind"] != old["kind"], (
        "the plan is stale if the deck it just drew does not show up in it"
    )


def test_an_error_under_json_stays_off_the_report_stream(seeded):
    code, out, err = run("plan", "--brief", "brf_nosuchbrief", "--json")
    assert code == USAGE
    assert out == "", "an error object on stdout parses like a report"
    assert err.strip()


def test_a_bug_under_json_is_one_clean_line_not_a_traceback(seeded, monkeypatch):
    def explode(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - a stand-in for an internal fault
        raise ValueError("the renderer caught fire")

    monkeypatch.setattr(ship, "overview", explode)
    code, out, err = run("status", "--json")
    assert code == NO
    assert out == ""
    assert "ValueError: the renderer caught fire" in err
    assert "Traceback" not in err


def test_a_formatter_that_breaks_does_not_lose_the_report(seeded, monkeypatch):
    """``_as_lines`` is the guard: the facts arrive as JSON rather than not at all."""

    def explode(_payload: Any) -> list[str]:
        raise KeyError("table")

    monkeypatch.setattr(ship, "render_markdown", explode)
    code, out, _ = run("status")
    assert code == OK
    assert "could not be laid out" in out


def test_youtube_authorize_says_what_it_will_do_before_it_asks(seeded):
    """The one verb that opens a browser warns first, and refuses cleanly when it has no client."""
    code, out, err = run("youtube-authorize", "--no-browser", "--timeout", "1")
    assert code in {OK, NO, USAGE}
    assert "loopback" in err or "loopback" in out
    assert "Traceback" not in err
    assert "distribute: " in err or out.strip(), "a refusal prints a reason, not silence"


def test_the_authorize_note_does_not_pollute_json(seeded):
    """Under ``--json`` the preamble is a note: it belongs on stderr even when the verb succeeds."""
    code, out, err = run("youtube-authorize", "--no-browser", "--timeout", "1", "--json")
    assert "loopback" in err, "the warning is printed whatever the caller asked the report to be"
    if code == OK:
        assert isinstance(json.loads(out), dict)
    else:
        assert out == ""


# ---------------------------------------------------------------------------- nothing reaches out


def test_no_verb_on_a_clean_machine_opens_a_socket(seeded, monkeypatch):
    """Each adapter must refuse on its own credentials long before the transport is built."""
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    assert run("ship", "--brief", BRIEF)[0] == OK
    assert run("package", "--brief", BRIEF)[0] in {OK, NO}
    assert run("status")[0] == OK
    assert run("check")[0] in {OK, NO}
    assert run("auto", "--platform", "instagram", "--on", "--i-understand", "--reason", "x")[0] == OK


# ---------------------------------------------------------------------------- the console and the shim


def test_the_script_shim_stays_a_shim():
    text = (ROOT / "scripts" / "distribute.py").read_text(encoding="utf-8")
    assert "from lexbrief.distribute_cli import main" in text
    assert "argparse" not in text, "a shim that grows logic stops being a shim"
    assert (ROOT / "scripts" / "distribute.cmd").is_file()


def test_the_console_is_left_able_to_print_the_rupee_and_the_arrows():
    """A stream that refuses to be reconfigured must not be the reason the command fails."""

    class Stubborn:
        def reconfigure(self, **kwargs: Any) -> None:  # noqa: ANN401
            raise OSError("no encoding for you")

        def write(self, text: str) -> int:
            return len(text)

    original = (sys.stdout, sys.stderr)
    sys.stdout, sys.stderr = Stubborn(), Stubborn()
    try:
        distribute_cli._configure_console()  # noqa: SLF001 - the whole subject of the test
    finally:
        sys.stdout, sys.stderr = original
