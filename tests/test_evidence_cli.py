"""The evidence command, exercised in-process against a sandbox database.

``evidence.cmd`` is what the owner actually types, so these tests run ``main()`` rather than the
functions underneath it: exit codes, stdout, the ``--json`` contract and the refusal paths are the
product here. Each test points ``LEXBRIEF_DATA_ROOT`` at its own temporary directory because
``backfill``, ``verify`` and ``status`` take a real database backup before they write — running
them against ``C:\\LexBrief\\data`` would put scratch rows and backup files in front of the owner.

Two invariants are worth more than the rest: ``--dry-run`` writes nothing *and* backs nothing up,
and no command in this file edits a brief or a content item.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

NOW = "2026-12-11T09:00:00+00:00"
URL = "https://example.com/orders/meridian-ships"
SOURCE = (
    "MUMBAI: A division bench of the Bombay High Court on Monday in Meridian Ships Ltd v. Port of "
    "Mumbai Trust (2024) 3 SCR 456 read Section 37 of the Arbitration and Conciliation Act, 1996 "
    "and refused to set aside the award of Rs 4.2 crore, saying: "
    "\u201cThe tribunal was not guilty of misconduct.\u201d A copy of the order is at " + URL + "."
)
CLEAN_LEAD = (
    "The Bombay High Court refused to interfere with an award in Meridian Ships Ltd v. Port of"
    " Mumbai Trust (2024) 3 SCR 456, reading Section 37 of the Arbitration and Conciliation Act,"
    " 1996."
)
FABRICATED_LEAD = (
    "The Bombay High Court refused to interfere with an award in Vodafone Satellite Ltd v."
    " Indian Railways Finance Corp (2031) 9 SCR 999, reading Section 99 of the Arbitration and"
    " Conciliation Act, 1996."
)
CONTEXT = {
    "facts": ["The bench refused to set aside the award."],
    "numbers": ["The award was Rs 4.2 crore."],
    "quotes": [{"text": "The tribunal was not guilty of misconduct.", "speaker": "The bench"}],
    "legal_or_policy_points": [
        "Section 37 of the Arbitration and Conciliation Act, 1996 sets the grounds."
    ],
    "uncertainties": ["An appeal may follow."],
}


@pytest.fixture()
def script():
    spec = importlib.util.spec_from_file_location(
        "lexbrief_evidence_script", ROOT / "scripts" / "evidence.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def sandbox(script, tmp_path, monkeypatch):  # noqa: ARG001 - script is the point of the fixture
    """A fresh database holding one brief, its stored article and its content item."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    conn = connect(settings.database_file)
    _seed(conn)
    conn.close()
    return {"root": tmp_path, "settings": settings}


def _seed(conn: sqlite3.Connection, *, lead: str = CLEAN_LEAD, brief_id: str = "brf_r") -> None:
    conn.execute("DELETE FROM briefs WHERE brief_id = ?", (brief_id,))
    conn.execute("DELETE FROM content_items WHERE item_id = 'itm_r'")
    conn.execute(
        "INSERT OR REPLACE INTO events (event_id, domain, title, event_date, article_count,"
        " status, created_at, updated_at)"
        " VALUES ('evt_r', 'courts', 'High Court upholds award', '2026-12-11', 1, 'briefed', ?, ?)",
        (NOW, NOW),
    )
    conn.execute("DELETE FROM event_sources WHERE event_id = 'evt_r'")
    conn.execute(
        "INSERT OR REPLACE INTO articles (article_id, source, domain, url, title, cleaned_text,"
        " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
        " VALUES ('art_r', 'pti', 'courts', ?, ?, ?, 'hash_r', ?, ?, '', ?, ?)",
        (URL, "Bombay HC upholds arbitral award", SOURCE, len(SOURCE), NOW, NOW,
         "2026-12-11T08:00:00+00:00"),
    )
    conn.execute(
        "INSERT OR REPLACE INTO event_sources (event_id, article_id, url, source, title,"
        " similarity, added_at) VALUES ('evt_r', 'art_r', ?, 'pti', ?, 0.9, ?)",
        (URL, "Bombay HC upholds arbitral award", NOW),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO briefs (brief_id, event_id, model, prompt_version, status,
            headline, lead, what_happened, body, why_it_matters, key_points_json, caveats_json,
            context_json, publish_status, review_status, created_at, updated_at)
        VALUES (?, 'evt_r', 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?, ?, ?, ?, ?, ?, ?,
            'pending', 'draft', ?, ?)
        """,
        (
            brief_id,
            "High Court upholds award in Meridian Ships case",
            lead,
            f"\u201cThe tribunal was not guilty of misconduct,\u201d the bench said, per {URL}.",
            "The award stands.",
            "Why it matters for arbitrators.",
            '["The bench read Section 37"]',
            '["Only one source was stored"]',
            json.dumps(CONTEXT),
            NOW,
            NOW,
        ),
    )
    conn.execute(
        "INSERT OR REPLACE INTO content_items (item_id, kind, domain, title, state, event_id,"
        " brief_id, created_at, updated_at) VALUES ('itm_r', 'brief', 'courts', ?, 'verified',"
        " 'evt_r', ?, ?, ?)",
        ("High Court upholds award in Meridian Ships case", brief_id, NOW, NOW),
    )
    conn.commit()


def _db(sandbox) -> sqlite3.Connection:
    # The sandbox database is a file, so a fresh connection here sees what the CLI committed.
    return sqlite3.connect(sandbox["settings"].database_file)


def _rows(sandbox, sql: str, params: tuple = ()) -> list[tuple]:
    conn = _db(sandbox)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_summary_on_a_fresh_ledger_says_so(script, sandbox, capsys) -> None:
    assert script.main(["summary"]) == 0
    out = capsys.readouterr().out
    assert "0 claim(s)" in out
    assert "no verification report has been generated yet" in out
    assert script.main(["summary", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["totals"]["claims"] == 0 and payload["reports"] == []


def test_backfill_dry_run_writes_and_backs_up_nothing(script, sandbox, capsys) -> None:
    assert script.main(["backfill", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run: nothing was written" in out
    assert _rows(sandbox, "SELECT COUNT(*) FROM evidence_claims") == [(0,)]
    assert list((sandbox["root"] / "backups").glob("*")) == [], "a read should not copy the database"


def test_backfill_creates_claims_and_a_backup_then_is_idempotent(script, sandbox, capsys) -> None:
    assert script.main(["backfill"]) == 0
    capsys.readouterr()
    created = _rows(sandbox, "SELECT COUNT(*) FROM evidence_claims")[0][0]
    assert created == 5, "four kinds of statement plus the admitted uncertainty"
    assert list((sandbox["root"] / "backups").glob("*.db")), "a write is preceded by a backup"
    assert script.main(["backfill"]) == 0
    assert _rows(sandbox, "SELECT COUNT(*) FROM evidence_claims") == [(created,)]


def test_backfill_never_touches_a_brief_or_a_content_item(script, sandbox, capsys) -> None:
    before = _rows(
        sandbox, "SELECT brief_id, headline, status, publish_status FROM briefs"
    ) + _rows(sandbox, "SELECT item_id, state, title FROM content_items")
    assert script.main(["backfill"]) == 0
    assert script.main(["verify", "--all"]) == 0
    assert script.main(["report", "--brief", "brf_r"]) == 0
    capsys.readouterr()
    assert _rows(
        sandbox, "SELECT brief_id, headline, status, publish_status FROM briefs"
    ) + _rows(sandbox, "SELECT item_id, state, title FROM content_items") == before


def test_verify_recomputes_and_reports_what_moved(script, sandbox, capsys) -> None:
    # ``--no-verify`` writes the rows without checking them, so the next command has a real
    # before-and-after to show rather than agreeing with itself.
    assert script.main(["backfill", "--no-verify"]) == 0
    capsys.readouterr()
    assert {row[0] for row in _rows(sandbox, "SELECT status FROM evidence_claims")} == {
        "unverified"
    }
    assert script.main(["verify", "--all"]) == 0
    out = capsys.readouterr().out
    assert "item(s) recomputed" in out
    assert "unverified →" in out, "the moves are shown as before → after"
    statuses = {row[0] for row in _rows(sandbox, "SELECT status FROM evidence_claims")}
    assert "verified" in statuses, "the quotation the stored article carries earns it"


def test_verify_demands_exactly_one_scope(script, sandbox, capsys) -> None:
    with pytest.raises(SystemExit) as nothing:
        script.main(["verify"])
    assert nothing.value.code == 2
    with pytest.raises(SystemExit) as both:
        script.main(["verify", "--item", "itm_r", "--brief", "brf_r"])
    assert both.value.code == 2, "an either/or must not be resolved by precedence"
    capsys.readouterr()


def test_report_stores_a_row_and_json_agrees_with_it(script, sandbox, capsys) -> None:
    assert script.main(["report", "--brief", "brf_r", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == "review", "the piece's identifiers are the stored ones"
    assert report["ready_for_approval"] is True
    assert report["stored"]["created"] is True
    assert _rows(
        sandbox, "SELECT ready_for_approval, cost_inr FROM verification_reports"
    ) == [(1, 0.0)]


def test_a_fabricated_cause_title_makes_the_cli_say_blocked(script, sandbox, capsys) -> None:
    conn = _db(sandbox)
    _seed(conn, lead=FABRICATED_LEAD)
    conn.close()
    assert script.main(["report", "--brief", "brf_r"]) == 0
    out = capsys.readouterr().out
    assert "verdict: blocked" in out
    assert "ready for approval: no" in out
    assert "BLOCK case_name" in out
    assert "override needed for: fabrication_risk" in out
    assert _rows(sandbox, "SELECT ready_for_approval FROM verification_reports") == [(0,)]


def test_report_can_be_read_without_recording_it(script, sandbox, capsys) -> None:
    assert script.main(["report", "--item", "itm_r", "--no-store"]) == 0
    assert "report ver_" in capsys.readouterr().out
    assert _rows(sandbox, "SELECT COUNT(*) FROM verification_reports") == [(0,)]


def test_report_writes_the_markdown_a_reviewer_reads(script, sandbox, capsys) -> None:
    target = sandbox["root"] / "reports" / "verify.md"
    assert script.main(["report", "--brief", "brf_r", "--markdown", str(target)]) == 0
    assert "markdown:" in capsys.readouterr().out, "the note belongs where the owner reads it"
    text = target.read_text(encoding="utf-8")
    assert text.startswith("# Verification report")
    assert "## Blockers (0)" in text
    second = sandbox["root"] / "reports" / "second.md"
    assert script.main(
        ["report", "--brief", "brf_r", "--json", "--markdown", str(second)]
    ) == 0
    captured = capsys.readouterr()
    json.loads(captured.out)
    assert "markdown:" in captured.err, "a progress note must not corrupt --json on stdout"


def test_claims_lists_weakest_first_and_can_be_scoped(script, sandbox, capsys) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["claims", "--item", "itm_r"]) == 0
    out = capsys.readouterr().out
    assert "weakest first" in out
    assert "requires_human_review" in out or "unverified" in out
    assert script.main(["claims", "--brief", "brf_r", "--status", "unverified", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {row["status"] for row in payload["claims"]} in (set(), {"unverified"})
    assert script.main(["claims"]) == 0, "the whole ledger is a legitimate scope"
    capsys.readouterr()


def test_claims_for_an_unsynced_brief_points_at_the_fix(script, sandbox, capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        script.main(["claims", "--brief", "brf_never_synced"])
    assert "content.py sync" in str(exit_info.value)


def test_show_prints_one_claim_with_its_evidence_trail(script, sandbox, capsys) -> None:
    script.main(["backfill"])
    claim_id = _rows(
        sandbox, "SELECT claim_id FROM evidence_claims WHERE kind = 'quote'"
    )[0][0]
    capsys.readouterr()
    assert script.main(["show", claim_id]) == 0
    out = capsys.readouterr().out
    assert "The tribunal was not guilty of misconduct." in out
    assert "citation(s):" in out and URL[:40] in out
    assert "identifiers:" in out
    assert script.main(["show", "clm_nonsense"]) == 1
    assert "no claim clm_nonsense" in capsys.readouterr().err


def test_show_says_so_when_nothing_supports_a_claim(script, sandbox, capsys) -> None:
    script.main(["backfill", "--no-verify"])
    claim_id = _rows(
        sandbox, "SELECT claim_id FROM evidence_claims WHERE kind = 'factual'"
    )[0][0]
    capsys.readouterr()
    assert script.main(["show", claim_id]) == 0
    assert "no citation is linked" in capsys.readouterr().out


def test_status_records_an_owner_decision_and_refuses_without_a_reason(
    script, sandbox, capsys
) -> None:
    script.main(["backfill"])
    claim_id = _rows(
        sandbox, "SELECT claim_id FROM evidence_claims WHERE kind = 'uncertain'"
    )[0][0]
    capsys.readouterr()
    with pytest.raises(SystemExit):
        script.main(["status", claim_id, "--set", "verified"])
    capsys.readouterr()
    assert script.main(
        ["status", claim_id, "--set", "verified", "--reason", "checked against the wire copy"]
    ) == 0
    out = capsys.readouterr().out
    assert "→ verified" in out and "owner:" in out
    assert _rows(
        sandbox, "SELECT rationale FROM evidence_claims WHERE claim_id = ?", (claim_id,)
    )[0][0].startswith("owner:")
    assert script.main(["status", "clm_nope", "--set", "verified", "--reason", "x"]) == 1
    assert "evidence: no claim" in capsys.readouterr().err


def test_a_manual_status_survives_verify_and_says_it_was_held(script, sandbox, capsys) -> None:
    script.main(["backfill"])
    claim_id = _rows(
        sandbox, "SELECT claim_id FROM evidence_claims WHERE kind = 'factual'"
    )[0][0]
    script.main(["status", claim_id, "--set", "outdated", "--reason", "superseded in January"])
    capsys.readouterr()
    assert script.main(["verify", "--all"]) == 0
    assert "held for the owner" in capsys.readouterr().out
    assert _rows(
        sandbox, "SELECT status FROM evidence_claims WHERE claim_id = ?", (claim_id,)
    ) == [("outdated",)]


def test_identifiers_of_a_brief_read_against_its_own_sources(script, sandbox, capsys) -> None:
    assert script.main(["identifiers", "--brief", "brf_r"]) == 0
    out = capsys.readouterr().out
    assert "verdict: review" in out
    assert "source unit(s)" in out


def test_identifiers_of_a_bare_file_is_honest_about_having_nothing_to_compare(
    script, sandbox, capsys
) -> None:
    note = sandbox["root"] / "draft.md"
    note.write_text(
        "In Meridian Ships Ltd v. Port of Mumbai Trust (2024) 3 SCR 456 the Bombay High Court"
        " read Section 37 of the Arbitration and Conciliation Act, 1996.",
        encoding="utf-8",
    )
    assert script.main(["identifiers", "--file", str(note)]) == 0
    out = capsys.readouterr().out
    assert "unchecked" in out
    assert "reported as unchecked rather than cleared" in out
    assert script.main(["identifiers", "--file", str(sandbox["root"] / "nope.md")]) == 1
    assert "no such file" in capsys.readouterr().err


def test_a_json_error_is_machine_readable_and_no_traceback_leaks(
    script, sandbox, capsys
) -> None:
    assert script.main(
        ["status", "clm_nonsense", "--set", "verified", "--reason", "x", "--json"]
    ) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["error"] == "no claim clm_nonsense"
    assert "evidence: no claim clm_nonsense" in captured.err, "the human line goes to stderr"
    assert "Traceback" not in captured.err and "Traceback" not in captured.out


def test_no_subcommand_is_accepted(script, sandbox, capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        script.main([])
    assert exit_info.value.code == 2, "argparse usage error, not a silent success"
    capsys.readouterr()


def test_every_documented_command_is_wired(script, sandbox, capsys) -> None:
    parser = script.build_parser()
    choices = set(parser._subparsers._group_actions[0].choices)  # noqa: SLF001 - introspection
    assert choices == {
        "summary", "claims", "show", "backfill", "verify", "status", "report", "identifiers"
    }
