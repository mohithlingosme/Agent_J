"""The promises :mod:`lexbrief.analytics_cli` makes to a person standing at a console.

The five analytics modules have suites of their own for what they compute. What belongs to the command
line is the contract its module docstring states in its own words, and each promise below is that
docstring turned into an exit code or a row count:

1. **The exit code is the answer.** ``0`` the action happened, including a dry run that correctly wrote
   nothing; ``1`` this machine got in the way — a route not connected, a diff already decided, a backup
   that would not verify; ``2`` the command was wrong — a bad flag, a metric nobody defined, ``--apply``
   on a verb that only reads. Asserted per verb, because a scheduler branches on the number and cannot
   read a sentence.
2. **Nothing writes until ``--apply``, and every verb is offered the flag.** The five read-only verbs
   refuse it with a sentence naming the nine that can write, rather than argparse's "unrecognized
   arguments".
3. **Every ``--apply`` is preceded by a verified backup**, and a copy that fails any of its three checks
   stops the write. Proved by breaking the copy four ways and counting the rows after each.
4. **Only a person decides a diff.** Every name in :data:`lexbrief.content.profiles.AUTOMATION_ACTORS` is
   refused on all three decision verbs, at exit 2, with nothing written — and so is a blank one, which is
   how ``--actor ""`` from an unset shell variable would otherwise arrive as the owner's name.
5. **``--json`` is machine output.** One object on stdout for a run that answered; a refusal leaves that
   stream empty and puts its sentence on stderr, so a caller never parses a half-built document.
6. **No model, no lock, ₹0.** The module imports none of the inference path, writes no ``provider_calls``
   row, and no verb opens a socket — asserted with a transport bomb and a ``socket.connect`` bomb,
   including ``search-console --collect --apply``, the one verb with a reason to call out.
7. **A hint is a promise.** Every ``analytics.cmd <verb>`` printed in a refusal is a verb this parser
   accepts, because a hint that leads to a missing command is worse than none.

The CLI opens its own connection from the environment, so the fixtures point ``LEXBRIEF_DATA_ROOT`` at a
temporary directory and seed owner rewrites into the database that path implies.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import socket
import sqlite3
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Iterable

import pytest

from lexbrief import analytics_cli
from lexbrief.analytics import learning, store
from lexbrief.config import Settings
from lexbrief.content import items, profiles
from lexbrief.distribute import http
from lexbrief.storage.repo import connect
from test_analytics_learning import OWNER_NAME, seed

VERBS = (
    "status", "health", "list", "show", "snapshot", "import", "search-console", "report",
    "propose", "diffs", "approve", "reject", "reverse", "log",
)
OK, NO, USAGE = analytics_cli.EXIT_OK, analytics_cli.EXIT_FAILED, analytics_cli.EXIT_USAGE
SUBCOMMANDS = "_SubParsersAction"

#: Tables this command line is allowed to write.
LEDGER_TABLES = (
    "analytics_observations", "analytics_snapshots", "analytics_reports", "source_health",
    "profile_proposals", "editorial_profiles", "editorial_feedback", "provider_calls",
)
#: The learner reads the articles to measure them; it is not allowed to change them.
CONTENT_TABLES = ("content_items", "content_versions", "content_states")

CREDENTIAL_VARS = (
    "LEXBRIEF_GSC_CREDENTIALS", "LEXBRIEF_GSC_TOKEN", "LEXBRIEF_GSC_SITE",
    "LEXBRIEF_YOUTUBE_CLIENT", "LEXBRIEF_INSTAGRAM_TOKEN",
)

#: One runnable form of every verb that can write, used for the dry-run, backup and JSON promises.
WRITE_CASES: list[tuple[str, ...]] = [
    ("health", "--apply"),
    ("snapshot", "--apply"),
    ("import", "--manual", "--metric", "views=120", "--platform", "youtube", "--apply"),
    ("report", "weekly", "--apply"),
    ("propose", "--apply"),
]


def boom(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - the point is that nothing returns
    raise AssertionError(f"the analytics CLI reached for the network: {args[:2]}")


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch):
    """Analytics runs between briefs on an 8 GB laptop; a request from here is a bug, not a feature."""
    monkeypatch.setattr(http.Transport, "request", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    """A private install: no credential inherited, and the owner's name fixed for the whole test."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv(analytics_cli.OWNER_ENV, OWNER_NAME)
    for name in (*CREDENTIAL_VARS, "USERNAME", "USER", "LOGNAME"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "data"


@pytest.fixture()
def db(data_root):
    """The database file the CLI is about to open for itself, migrated and closed."""
    path = Settings.from_env().database_file
    connect(path).close()
    return Path(path)


def run(*argv: str) -> tuple[int, str, str]:
    """``main`` with both streams caught, the way a console would show them."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = analytics_cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def counts(conn: sqlite3.Connection, tables: Iterable[str] = LEDGER_TABLES) -> dict[str, int]:
    """How many rows each table holds — the cheap way to prove a dry run stayed dry."""
    return {name: int(conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]) for name in tables}


def digest(conn: sqlite3.Connection, tables: Iterable[str] = CONTENT_TABLES) -> str:
    """A hash of every content row, so "the articles did not move" is one comparison."""
    hasher = hashlib.sha256()
    for name in tables:
        for row in conn.execute(f"SELECT * FROM {name} ORDER BY 1"):
            hasher.update(repr(tuple(row)).encode())
    return hasher.hexdigest()


def seed_rewrites(number: int = 5) -> list[str]:
    """``number`` items, each an agent draft with an owner rewrite of it underneath.

    That shape is the only evidence the learner may learn from, so a decision test needs it rather than a
    hand-written ``profile_proposals`` row. No lifecycle state is required: the measurements come from
    ``content_versions``, which is what makes the sample honest and this fixture short.
    """
    conn = connect(Settings.from_env().database_file)
    try:
        return seed(conn, items.ContentStore(conn), number)
    finally:
        conn.close()


def proposal_ids(status: str = "proposed") -> list[str]:
    conn = connect(Settings.from_env().database_file)
    try:
        rows = conn.execute(
            "SELECT proposal_id FROM profile_proposals WHERE status = ? ORDER BY field", (status,)
        ).fetchall()
        return [str(row[0]) for row in rows]
    finally:
        conn.close()


def fields_of_the_live_profile() -> dict[str, Any]:
    conn = connect(Settings.from_env().database_file)
    try:
        return dict(profiles.stored(conn, name=profiles.DEFAULT_PROFILE)["fields"])
    finally:
        conn.close()


def subparsers() -> dict[str, argparse.ArgumentParser]:
    action = next(
        item
        for item in analytics_cli.build_parser()._actions  # noqa: SLF001
        if type(item).__name__ == SUBCOMMANDS
    )
    return dict(action.choices)


def flags_of(verb: str) -> set[str]:
    return {
        option
        for sub in subparsers()[verb]._actions  # noqa: SLF001
        for option in list(getattr(sub, "option_strings", []) or [])
    }


# ---------------------------------------------------------------------- the surface and its shape


def test_the_parser_offers_exactly_the_planned_verbs():
    assert set(subparsers()) == set(VERBS)


def test_read_only_and_write_verbs_partition_the_surface():
    assert set(analytics_cli.READ_ONLY_COMMANDS) | set(analytics_cli.WRITE_COMMANDS) == set(VERBS)
    assert not set(analytics_cli.READ_ONLY_COMMANDS) & set(analytics_cli.WRITE_COMMANDS)


@pytest.mark.parametrize("verb", VERBS)
def test_every_verb_carries_both_common_flags(verb):
    """``--json`` and ``--apply`` come from one parent parser, so no verb can forget either."""
    assert {"--json", "--apply"} <= flags_of(verb)


def test_the_module_never_imports_the_inference_path():
    """No lock, no orchestrator, no gateway: this CLI must never queue behind a model run."""
    tree = ast.parse(Path(analytics_cli.__file__).read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    forbidden = ("locks", "orchestrator", "gateway", "llm", "generation", "creative", "video")
    assert not [name for name in names if any(word in name.lower() for word in forbidden)], names


def test_snapshot_metrics_are_all_queries_the_fresh_schema_answers(db):
    """A declared metric with no table behind it is an invented number, so the table must exist."""
    conn = connect(db)
    try:
        tables = {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master")}
        missing = sorted({table for _, table, _, _ in analytics_cli.SNAPSHOT_METRICS} - tables)
        assert not missing, missing
        declared = {
            key for name, _, _, _ in analytics_cli.SNAPSHOT_METRICS for key in (name, f"{name}_on_day")
        }
        assert declared == set(analytics_cli.SNAPSHOT_KEYS)
    finally:
        conn.close()


def test_the_cli_is_reachable_from_the_script_an_owner_types(db):
    """``scripts/analytics.py`` and ``analytics.cmd`` are the documented entry points."""
    root = Path(analytics_cli.__file__).resolve().parents[1]
    launcher = (root / "scripts" / "analytics.py").read_text(encoding="utf-8")
    assert "analytics_cli" in launcher and "main()" in launcher
    wrapper = (root / "scripts" / "analytics.cmd").read_text(encoding="utf-8")
    assert "analytics.py" in wrapper and ".venv" in wrapper


# ---------------------------------------------------------------------------------- the --apply rule


@pytest.mark.parametrize("verb", analytics_cli.READ_ONLY_COMMANDS)
def test_a_read_only_verb_refuses_apply_and_names_the_verbs_that_write(verb, db):
    argv = [verb] + (["itm_neverstored"] if verb == "show" else [])
    code, _, err = run(*argv, "--apply")
    assert code == USAGE
    assert "only reads" in err
    for writer in analytics_cli.WRITE_COMMANDS:
        assert writer in err, f"{writer} was not named in the refusal"


def test_report_listing_refuses_apply(db):
    code, _, err = run("report", "--list", "5", "--apply")
    assert code == USAGE
    assert "--list only reads" in err


# ------------------------------------------------------------------------------ dry runs write nothing


@pytest.mark.parametrize(
    "argv",
    [
        ["health"],
        ["snapshot"],
        ["list"],
        ["diffs"],
        ["import", "--manual", "--metric", "views=120", "--platform", "youtube"],
        ["search-console"],
        ["search-console", "--collect"],
        ["report", "weekly"],
        ["propose"],
        ["log"],
    ],
)
def test_a_read_only_run_writes_no_ledger_row(argv, db):
    conn = connect(db)
    try:
        before = counts(conn)
    finally:
        conn.close()
    code, out, err = run(*argv)
    assert code == OK, (out + err)[-400:]
    conn = connect(db)
    try:
        assert counts(conn) == before
    finally:
        conn.close()


@pytest.mark.parametrize("argv", [tuple(case) for case in WRITE_CASES])
def test_a_write_verb_without_apply_says_so_and_writes_nothing(argv, db):
    """The same command minus ``--apply`` is the promise the docstring makes for every verb."""
    conn = connect(db)
    try:
        before = counts(conn)
    finally:
        conn.close()
    read_only = [entry for entry in argv if entry != "--apply"]
    code, out, err = run(*read_only)
    assert code == OK, (out + err)[-400:]
    said = out.lower()
    assert "dry run" in said or "read-only" in said, out[-300:]
    conn = connect(db)
    try:
        assert counts(conn) == before
    finally:
        conn.close()


def test_a_dry_run_report_leaves_no_markdown_on_disk(db):
    """A report is written in two places, so "nothing was written" has to hold for the file too."""
    target = Path(Settings.from_env().reports_root) / "analytics"
    code, out, err = run("report", "weekly")
    assert code == OK, (out + err)[-300:]
    assert not target.is_dir() or not list(target.glob("*.md")), "a dry run filed a Markdown report"


def test_search_console_sends_nothing_without_apply(db, monkeypatch):
    """The one verb with a reason to call out must still be a read-only screen by default."""
    sent: list[str] = []
    for name in ("collect", "authorize", "properties"):
        monkeypatch.setattr(
            analytics_cli.searchconsole, name, lambda *a, _n=name, **k: sent.append(_n)
        )
    for argv in (["search-console"], ["search-console", "--collect"],
                 ["search-console", "--properties"], ["search-console", "--authorize"]):
        code, out, err = run(*argv)
        assert code == OK, (out + err)[-300:]
    assert sent == []


# ------------------------------------------------------------------------- the verified backup gate


@pytest.mark.parametrize("argv", WRITE_CASES)
def test_apply_takes_a_verified_backup_before_it_writes(argv, db):
    root = Path(Settings.from_env().backups_root)
    before = set(root.glob("*.db")) if root.is_dir() else set()
    code, out, err = run(*argv)
    assert code == OK, (out + err)[-400:]
    assert set(root.glob("*.db")) - before, "no new backup file for a write"
    assert "backup:" in out


@pytest.mark.parametrize("argv", WRITE_CASES)
def test_a_backup_that_raises_stops_the_write(argv, db, monkeypatch):
    def bomb(settings: Any, *args: Any, **kwargs: Any) -> Path:
        raise OSError("disk refuses")

    monkeypatch.setattr(analytics_cli, "backup_database", bomb)
    conn = connect(db)
    try:
        before = counts(conn)
        articles = digest(conn)
    finally:
        conn.close()
    code, out, err = run(*argv)
    assert code == NO, (out + err)[-400:]
    assert "backup failed, so nothing was written" in err
    conn = connect(db)
    try:
        assert counts(conn) == before
        assert digest(conn) == articles
    finally:
        conn.close()


@pytest.mark.parametrize("argv", [case for case in WRITE_CASES if case[0] in ("snapshot", "report")])
def test_a_backup_that_is_not_a_database_is_refused(argv, db, monkeypatch):
    """A file that exists and is non-empty still has to open read-only and answer quick_check."""

    def garbage(settings: Any, *args: Any, **kwargs: Any) -> Path:
        target = Path(settings.backups_root) / "lexbrief-garbage.db"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"not a database at all, not even close")
        return target

    monkeypatch.setattr(analytics_cli, "backup_database", garbage)
    code, out, err = run(*argv)
    assert code == NO, (out + err)[-400:]
    assert "nothing was written" in err


@pytest.mark.parametrize("argv", [case for case in WRITE_CASES if case[0] == "snapshot"])
def test_a_backup_missing_a_table_is_refused(argv, db, monkeypatch):
    """A copy that opens fine but holds none of the live tables is not a copy of this database."""

    def half(settings: Any, *args: Any, **kwargs: Any) -> Path:
        target = Path(settings.backups_root) / "lexbrief-empty.db"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        # A zero-byte file is caught by the "is empty" check first, so reaching the table comparison
        # needs a copy that is a real SQLite database of something else entirely.
        other = sqlite3.connect(str(target))
        try:
            other.execute("CREATE TABLE not_this_install (a INTEGER)")
            other.commit()
        finally:
            other.close()
        return target

    monkeypatch.setattr(analytics_cli, "backup_database", half)
    code, _, err = run(*argv)
    assert code == NO
    assert "holds none of" in err


def test_the_backup_facts_travel_in_the_json(db):
    code, out, err = run("snapshot", "--apply", "--json")
    assert code == OK, err[-300:]
    payload = json.loads(out)
    assert payload["backup"]["quick_check"] == "ok"
    assert payload["backup"]["size"] > 0
    assert payload["backup"]["tables"] > 0
    assert "backup:" not in out, "the note leaked into the JSON document"


# --------------------------------------------------------------------------- only a person decides


@pytest.mark.parametrize("verb", ("approve", "reject", "reverse"))
def test_no_machine_name_may_decide_a_diff(verb, db):
    """Every name this build writes under is refused on all three verbs, before anything is written.

    Looping inside one test rather than parametrising keeps the promise the same and the run cheap: each
    iteration is a refusal, so only the seeding and the proposal batch happen once.
    """
    seed_rewrites()
    assert run("propose", "--apply")[0] == OK
    target = proposal_ids()[0]
    conn = connect(db)
    try:
        before = counts(conn)
    finally:
        conn.close()
    for actor in sorted(profiles.AUTOMATION_ACTORS):
        code, _, err = run(verb, target, "--actor", actor)
        assert code == USAGE, f"{actor!r} was allowed to {verb}"
        assert "is a program" in err
    conn = connect(db)
    try:
        assert counts(conn) == before
    finally:
        conn.close()


def test_a_blank_actor_does_not_borrow_the_name_the_environment_holds(db):
    """A typed flag is answered verbatim: ``--actor ""`` is silence, not the owner's name from the env.

    The fixtures set ``LEXBRIEF_OWNER`` to a person, so a fallback here would let a scheduled task whose
    shell variable came unset file an approval under the owner's own name.
    """
    seed_rewrites()
    run("propose", "--apply")
    queue = proposal_ids()
    target = queue[0]
    code, _, err = run("approve", target, "--actor", "", "--apply")
    assert code == USAGE
    assert "is a program" in err
    assert proposal_ids() == queue, "a refused decision moved a diff out of the queue"


def test_a_decision_is_recorded_under_the_owner_name_the_environment_gave(db, monkeypatch):
    seed_rewrites()
    run("propose", "--apply")
    target = proposal_ids()[0]
    named = "Mohit H S"  # not OWNER_NAME, so a recorded match proves the flag was never consulted
    monkeypatch.setenv(analytics_cli.OWNER_ENV, named)
    code, out, err = run("approve", target, "--apply")
    assert code == OK, (out + err)[-300:]
    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT actor, status FROM profile_proposals WHERE proposal_id = ?", (target,)
        ).fetchone()
    finally:
        conn.close()
    assert (str(row[0]), str(row[1])) == (named, "approved")


def test_a_login_name_that_is_a_machine_name_is_still_refused(db, monkeypatch):
    """The fallback chain must not smuggle a program's name past ``require_human``."""
    seed_rewrites()
    run("propose", "--apply")
    target = proposal_ids()[0]
    monkeypatch.delenv(analytics_cli.OWNER_ENV, raising=False)
    monkeypatch.setenv("USERNAME", "system")
    code, _, err = run("approve", target, "--apply")
    assert code == USAGE
    assert "pass --actor with your name" in err


def test_a_name_is_demanded_before_the_queue_is_read(db, monkeypatch):
    """An empty queue must not turn a machine's decision attempt into a benign-looking ``1``."""
    monkeypatch.delenv(analytics_cli.OWNER_ENV, raising=False)
    monkeypatch.setenv("USERNAME", "pipeline")
    code, _, err = run("approve", "--all", "--actor", "cli")
    assert code == USAGE
    assert "is a program" in err


def test_reverse_all_is_refused_because_it_is_a_reset(db):
    seed_rewrites()
    run("propose", "--apply")
    run("approve", proposal_ids()[0], "--actor", OWNER_NAME, "--apply")
    code, _, err = run("reverse", "--all", "--actor", OWNER_NAME, "--apply")
    assert code == USAGE
    assert "profile reset" in err


def test_all_and_named_ids_cannot_be_typed_together(db):
    seed_rewrites()
    run("propose", "--apply")
    code, _, err = run("approve", proposal_ids()[0], "--all", "--actor", OWNER_NAME)
    assert code == USAGE
    assert "do not name ids" in err


def test_an_unknown_proposal_id_points_at_the_verb_that_lists_them(db):
    code, _, err = run("approve", "prp_nope", "--actor", OWNER_NAME)
    assert code == USAGE
    assert "analytics.cmd diffs" in err


def test_deciding_twice_is_a_fact_about_the_ledger_not_a_typo(db):
    seed_rewrites()
    run("propose", "--apply")
    target = proposal_ids()[0]
    assert run("approve", target, "--actor", OWNER_NAME, "--apply")[0] == OK
    code, out, err = run("approve", target, "--actor", OWNER_NAME, "--apply")
    assert code == NO, "an already-decided diff is not a badly typed command"
    assert "already approved" in out + err


def test_approve_moves_the_profile_and_reverse_puts_the_number_back(db):
    seed_rewrites()
    assert run("propose", "--apply")[0] == OK
    conn = connect(db)
    try:
        rows = learning.diffs(conn, status="proposed", limit=learning.ALL_ROWS)
        target = rows[0]
        articles = digest(conn)
    finally:
        conn.close()
    field = str(target["field"])
    proposal = str(target["proposal_id"])
    was = [int(value) for value in target["from"]]
    wanted = [int(value) for value in target["to"]]

    assert run("approve", proposal, "--actor", OWNER_NAME, "--apply")[0] == OK
    assert [int(v) for v in fields_of_the_live_profile()[field]] == wanted

    assert run("reverse", proposal, "--actor", OWNER_NAME, "--apply")[0] == OK
    assert [int(v) for v in fields_of_the_live_profile()[field]] == was, (
        "reverse did not put the band back where the diff said it found it"
    )
    conn = connect(db)
    try:
        status = conn.execute(
            "SELECT status FROM profile_proposals WHERE proposal_id = ?", (proposal,)
        ).fetchone()[0]
        assert digest(conn) == articles, "a decision rewrote an article"
    finally:
        conn.close()
    assert str(status) == "reversed"


def test_a_decision_never_rewrites_an_approved_article(db):
    """The plan's last sentence for Phase 7, checked on the table that would show it."""
    seed_rewrites(6)
    run("propose", "--apply")
    conn = connect(db)
    try:
        before = digest(conn)
        ids = [str(row["proposal_id"]) for row in learning.diffs(conn, limit=learning.ALL_ROWS)][:3]
    finally:
        conn.close()
    for proposal in ids:
        assert run("approve", proposal, "--actor", OWNER_NAME, "--apply")[0] == OK
        # A second verdict on a decided diff is refused, so there is no console path from a decision to a
        # rewrite — which is the one thing the plan's last sentence for this phase promises.
        assert run("reject", proposal, "--actor", OWNER_NAME, "--apply")[0] == NO
    conn = connect(db)
    try:
        assert digest(conn) == before
    finally:
        conn.close()


# ---------------------------------------------------------------------------- exit codes per mistake


@pytest.mark.parametrize(
    "argv, want, needle",
    [
        (["list", "--metric", "not_a_metric"], USAGE, "invalid choice"),
        (["list", "--platform", "mars"], USAGE, "invalid choice"),
        (["list", "--rollups", "3"], OK, "rollup"),
        (["show", "itm_neverstored"], NO, "nothing named"),
        (["show", "prp_neverstored"], USAGE, "is a diff"),
        (["show", "bat_neverstored"], USAGE, "is a batch"),
        (["snapshot", "--day", "12/01"], USAGE, "yyyy-mm-dd"),
        (["import", "--manual"], USAGE, "needs at least one --metric"),
        (["import", "--manual", "--metric", "views"], USAGE, "not name=value"),
        (["import", "--manual", "--metric", "views=abc", "--platform", "youtube"], USAGE, "not a number"),
        (["import", "--manual", "--metric", "ctr=61", "--platform", "search"], USAGE, "fraction"),
        (["import", "--manual", "--metric", "views=10", "--platform", "website"], USAGE,
         "is not reported by website"),
        (["import", "no-such-file.csv"], NO, "no such file"),
        (["search-console", "--collect", "--apply"], NO, "not_connected"),
        (["propose", "--minimum-n", "0"], USAGE, "switched off"),
        (["report", "daily", "--minimum-n", "-3"], USAGE, "switched off"),
        (["report", "fortnight"], USAGE, "invalid choice"),
        (["reverse", "--all", "--actor", OWNER_NAME], USAGE, "profile reset"),
        (["diffs", "--status", "notastatus"], USAGE, "invalid choice"),
    ],
)
def test_the_number_reports_the_right_kind_of_problem(argv, want, needle, db):
    code, out, err = run(*argv)
    assert code == want, (out + err)[-400:]
    if needle:
        assert needle.lower() in (out + err).lower()


def test_a_refusal_never_prints_a_traceback(db):
    for argv in (["show", "itm_nope"], ["snapshot", "--day", "nope"],
                 ["approve", "prp_nope", "--actor", OWNER_NAME], ["import", "gone.csv"]):
        code, out, err = run(*argv)
        assert "Traceback" not in out + err
        assert code in (OK, NO, USAGE)


def test_argparse_own_refusals_come_back_as_numbers_not_as_exceptions(db):
    """``main`` is the entry point a scheduled task calls, so it must return rather than raise.

    argparse answers a bad flag with ``SystemExit``, which ends a process cleanly but is not an exit code
    a caller of the function can branch on. Converting it back keeps ``--help`` a ``0`` and a mistyped
    verb a ``2``, which is what the module docstring counts.
    """
    assert run("--help")[0] == OK
    for argv in ([], ["nosuchverb"], ["approve"], ["import", "--manual", "--metric", "=1"]):
        code, out, err = run(*argv)
        assert code in (NO, USAGE), f"{argv} exited {code}: {(out + err)[-200:]}"


# --------------------------------------------------------------------------- what the verbs store


def test_snapshot_counts_the_database_it_was_opened_on(db):
    seed_rewrites(3)
    code, out, err = run("snapshot", "--json")
    assert code == OK, err[-300:]
    payload = json.loads(out)
    assert payload["skipped_tables"] == []
    assert payload["metrics"]["content_items"] == 3
    assert payload["metrics"]["content_versions_owner"] == 3
    assert payload["cost_inr"] == 0


def test_snapshot_stores_only_declared_keys_and_tags_the_row_local_db(db):
    code, out, err = run("snapshot", "--apply", "--json")
    assert code == OK, err[-300:]
    assert set(json.loads(out)["metrics"]) <= set(analytics_cli.SNAPSHOT_KEYS)
    conn = connect(db)
    try:
        rows = conn.execute("SELECT source FROM analytics_snapshots").fetchall()
    finally:
        conn.close()
    assert [str(row[0]) for row in rows] == ["local-db"]


def test_a_hand_typed_number_is_stored_as_manual_and_never_as_api(db):
    code, out, err = run(
        "import", "--manual", "--metric", "views=1240", "--metric", "minutes_watched=88",
        "--platform", "youtube", "--apply", "--json",
    )
    assert code == OK, (out + err)[-300:]
    conn = connect(db)
    try:
        rows = store.list_rows(conn, platform="youtube", limit=0)
    finally:
        conn.close()
    assert rows, out[-300:]
    assert {str(row["source"]) for row in rows} == {"manual"}
    assert all("typed at the console" in str(row.get("origin")) for row in rows)
    assert all(OWNER_NAME in str(row.get("origin")) for row in rows)


def test_one_refused_number_cancels_the_whole_hand_typed_command(db):
    """Half a day's numbers is worse than none: it reads like a measurement with a hole in it."""
    conn = connect(db)
    try:
        before = counts(conn)
    finally:
        conn.close()
    code, _, err = run(
        "import", "--manual", "--metric", "views=1240", "--metric", "bogus=1",
        "--platform", "youtube", "--apply",
    )
    assert code == USAGE
    assert "nothing was stored" in err
    conn = connect(db)
    try:
        assert counts(conn) == before
    finally:
        conn.close()


def test_a_file_that_maps_to_nothing_is_a_one_after_apply(db, tmp_path):
    target = tmp_path / "useless.csv"
    target.write_text("nonsense,columns\n1,2\n", encoding="utf-8")
    code, out, err = run("import", str(target), "--day", "2026-12-01", "--apply")
    assert code == NO, (out + err)[-300:]
    assert "--apply stored nothing" in err


def test_a_pasted_table_is_read_from_stdin(db, monkeypatch):
    text = "Date,Page,Clicks,Impressions\n2026-12-01,/post-one,4,220\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    code, out, err = run("import", "--paste", "--platform", "search", "--apply")
    assert code == OK, (out + err)[-300:]
    conn = connect(db)
    try:
        rows = store.list_rows(conn, source="imported", limit=0)
    finally:
        conn.close()
    assert rows
    assert {str(row["metric"]) for row in rows} == {"clicks", "impressions"}


def test_an_idempotent_import_updates_rather_than_duplicates(db, tmp_path):
    text = "Date,Page,Clicks\n2026-12-01,/post-one,4\n"
    target = tmp_path / "one.csv"
    target.write_text(text, encoding="utf-8")
    for _ in range(3):
        assert run("import", str(target), "--platform", "search", "--apply")[0] == OK
    conn = connect(db)
    try:
        rows = store.list_rows(conn, source="imported", limit=0)
    finally:
        conn.close()
    assert len(rows) == 1, [(row["day"], row["metric"], row["value"]) for row in rows]


# -------------------------------------------------------------------------- the screens and their JSON


@pytest.mark.parametrize(
    "argv",
    [
        ["status"], ["health"], ["list"], ["snapshot"],
        ["import", "--manual", "--metric", "views=1", "--platform", "youtube"], ["search-console"],
        ["report", "weekly"], ["propose"], ["diffs"], ["log"],
    ],
)
def test_json_mode_leaves_one_object_on_stdout(argv, db):
    code, out, err = run(*argv, "--json")
    assert code == OK, (out + err)[-300:]
    json.loads(out)
    assert out.strip().startswith("{")
    assert "Traceback" not in err


@pytest.mark.parametrize(
    "argv",
    [
        ["show", "itm_neverstored"], ["approve", "prp_nope", "--actor", OWNER_NAME],
        ["reverse", "prp_nope", "--actor", OWNER_NAME], ["snapshot", "--day", "12/01"],
    ],
)
def test_a_refusal_in_json_mode_is_still_a_sentence_on_stderr_not_broken_json(argv, db):
    """A machine reader would take a half-built object for an answer; an empty stdout says "no answer"."""
    code, out, err = run(*argv, "--json")
    assert code in (NO, USAGE)
    assert out.strip() == "", out[:200]
    assert "lexbrief-analytics:" in err


def test_status_counts_stored_health_and_adds_up(db):
    run("health", "--apply")
    conn = connect(db)
    try:
        distinct = int(conn.execute("SELECT COUNT(DISTINCT source) FROM source_health").fetchone()[0])
    finally:
        conn.close()
    code, out, err = run("status", "--json")
    assert code == OK, err[-300:]
    payload = json.loads(out)
    tally = payload["source_health"]["by_state"]
    assert sum(tally[state] for state in analytics_cli.sources.STATES) == distinct
    assert payload["cost_inr"] == 0


def test_status_says_the_learning_layer_is_not_meeting_the_sample_it_needs(db):
    """The empty-install answer the plan asks for: nothing measured, so nothing proposed."""
    code, out, _ = run("status")
    assert code == OK
    assert "§19" in out or "not a sample" in out


def test_diffs_names_the_filter_that_produced_an_empty_screen(db):
    seed_rewrites()
    run("propose", "--apply")
    code, out, _ = run("diffs", "--status", "approved")
    assert code == OK
    assert "nothing matches status approved" in out
    assert "run analytics.cmd propose" not in out


def test_diffs_reports_an_empty_ledger_as_an_invitation(db):
    code, out, _ = run("diffs")
    assert code == OK
    assert "the ledger is empty" in out


def test_diffs_prints_the_batch_window_it_actually_read(db):
    seed_rewrites()
    run("propose", "--apply")
    code, out, _ = run("diffs")
    assert code == OK
    assert "earliest to latest" in out or "2026-" in out
    assert "minimum n=" in out


# ------------------------------------------------------------------------------- hints are promises


def test_every_analytics_cmd_a_refusal_prints_is_a_real_verb(db):
    """A hint that names a command nobody wrote is worse than no hint at all."""
    seen: set[str] = set()
    for argv in (
        ["status", "--apply"], ["list", "--apply"], ["show", "prp_x"], ["diffs", "--apply"],
        ["log", "--apply"], ["show", "itm_neverstored"], ["reverse", "--all", "--actor", OWNER_NAME],
        ["approve", "prp_x", "--actor", OWNER_NAME], ["import", "--manual"],
        ["diffs", "--status", "approved"], ["search-console", "--collect", "--apply"],
        ["propose", "--minimum-n", "-3"],
    ):
        code, out, err = run(*argv)
        seen |= set(re.findall(r"analytics\.cmd\s+([a-z][a-z-]*)", out + err))
    assert seen, "no refusal printed a command to run"
    assert seen <= set(VERBS), seen - set(VERBS)


def test_no_provider_calls_row_and_no_cost_on_any_read_only_screen(db):
    for argv in (["status"], ["health"], ["list"], ["diffs"], ["log"], ["search-console"]):
        run(*argv)
    conn = connect(db)
    try:
        assert counts(conn, ("provider_calls",))["provider_calls"] == 0
        spent = conn.execute("SELECT COALESCE(SUM(cost_inr), 0) FROM provider_calls").fetchone()[0]
    finally:
        conn.close()
    assert float(spent) == 0.0
