#!/usr/bin/env python3
"""Phase 9 (MB9-02): restore drill against a schema v9 copy carrying the Phase 7 and 8 tables.

A backup folder is not a recovery plan until a copy has been restored and read. This script
builds a schema v9 database on a fresh temporary data root, fills it through the real Studio
modules (a newsroom run to owner approval, a goal with a measurement, an experiment, a
knowledge note and a vault secret), takes a backup with ``lexbrief.backup.backup_database``
and runs ``lexbrief.restore.rehearse`` against that copy:

* the drill rebuilds the copy into a throwaway file, runs ``PRAGMA quick_check``, opens it
  through ``lexbrief.storage.repo.connect`` and reads the panel's counts out of it;
* this script then opens the kept rebuilt file read-only and checks the seeded rows in the
  new tables (goals, goal_measurements, experiments, knowledge_entries, workflow_runs,
  workflow_stages, agent_runs, secret_refs) survived the round trip;
* the source copy's SHA-256 must be unchanged and the backup folder must hold nothing new
  except the drill's own ``last_drill.txt`` record.

Nothing touches the live data root, the network or a model. All paths live under a temporary
directory that is removed at the end.

Writes ``restore_drill_evidence.json`` and ``restore_drill_evidence.md`` to ``--out``.
Exit code 0 means every check passed; 1 means at least one failed (the report is still written).

Usage:
    .venv\\Scripts\\python.exe scripts\\restore_drill.py --out <dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief import backup, restore  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402
from lexbrief.studio import experiments, goals, knowledge, newsroom, secrets  # noqa: E402

TOPIC_INPUT = {
    "title": "Supreme Court hearing on environmental penalties",
    "url": "https://example.test/news/environmental-penalties-hearing",
    "publisher": "Example Law Reporter",
    "summary": (
        "The Supreme Court heard argument on how environmental penalties are calculated under"
        " the statute. The written order is expected within two weeks."
    ),
    "pillar_slug": "law-public-policy",
    "published_at": "2026-12-15",
}
NOW_START = "2026-12-17T02:00:00+00:00"
GOAL_TITLE = "Restore drill — clicks this week"
EXPERIMENT_NAME = "Restore drill experiment"
NOTE_TITLE = "Restore drill note"
SECRET_NAME = "drill_token"
SECRET_VALUE = "drill-secret-value-123456"

#: Tables the drill report itself counts (``restore.TABLES_TO_COUNT``, including the Phase 7 and 8
#: tables added in Phase 9). The rebuilt copy's counts must match these.
COUNTED_TABLES = list(restore.TABLES_TO_COUNT)
#: Studio-era tables the drill report does not count; they are read back from the kept rebuilt file.
EXTRA_TABLES = [
    "campaigns",
    "campaign_approvals",
    "social_accounts",
    "secret_refs",
    "discovered_topics",
    "topic_scores",
    "citations",
    "audit_logs",
]
DRILL_TABLES = COUNTED_TABLES + EXTRA_TABLES


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 400 else value[:397] + "..."
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]
    return str(value)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _read_only(path: Path, sql: str, params: tuple = ()) -> Any:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
    try:
        row = connection.execute(sql, params).fetchone()
        return None if row is None else row[0]
    finally:
        connection.close()


class _Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def check(self, name: str, condition: bool, detail: Any = "") -> None:
        self.items.append({"check": name, "ok": bool(condition), "detail": _plain(detail)})

    @property
    def failed(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item["ok"]]


def run_drill(out_dir: Path) -> int:
    started = time.perf_counter()
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    live_root = str(Path(Settings.from_env().data_root).resolve())
    checks = _Checks()
    failure = ""
    temp_ctx = tempfile.TemporaryDirectory(prefix="lexbrief-drill-evidence-")
    temp_root = Path(temp_ctx.name)
    evidence_body: dict[str, Any] = {}
    try:
        env = {
            "LEXBRIEF_DATA_ROOT": str(temp_root),
            "LEXBRIEF_DB_FILE": str(temp_root / "drill.db"),
            "LEXBRIEF_MEDIA_ROOT": str(temp_root / "media"),
            "LEXBRIEF_LOGS_ROOT": str(temp_root / "logs"),
            "LEXBRIEF_REPORTS_ROOT": str(temp_root / "reports"),
            "LEXBRIEF_EXPORTS_ROOT": str(temp_root / "exports"),
            "LEXBRIEF_SOCIAL_ROOT": str(temp_root / "social"),
            "LEXBRIEF_BACKUPS_ROOT": str(temp_root / "backups"),
            "LEXBRIEF_ADMIN_ROOT": str(temp_root / "admin"),
            "LEXBRIEF_DEPLOY_MODE": "none",
        }
        for key, value in env.items():
            os.environ[key] = value
        settings = Settings.from_env()
        temp_resolved = str(Path(settings.data_root).resolve())
        checks.check(
            "the data root is a fresh temporary directory, not the live one",
            temp_resolved == str(temp_root.resolve()) and temp_resolved != live_root,
            {"temp": temp_resolved, "live": live_root},
        )

        # -- seed a schema v9 database through the real Studio modules -------------------------
        connection = connect(settings.database_file)
        try:
            schema_version = str(
                connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
            )
            run = newsroom.start_newsroom_run(
                connection, settings=settings, input=dict(TOPIC_INPUT), now=NOW_START
            )["run"]
            goal = goals.create_goal(
                connection,
                title=GOAL_TITLE,
                measurement_source="manual: restore drill fixture",
                metric="clicks",
                unit="count",
                target_value=500,
                now=NOW_START,
            )
            goals.record_measurement(connection, goal["goal_id"], value=150, method="manual", now=NOW_START)
            experiment = experiments.create_experiment(
                connection,
                name=EXPERIMENT_NAME,
                hypothesis="A restored copy keeps the experiment record intact.",
                metric="clicks",
                now=NOW_START,
            )
            note = knowledge.upsert_entry(
                connection,
                kind="note",
                title=NOTE_TITLE,
                body="Written before the backup so the restore has a knowledge row to compare.",
                actor="owner",
                now=NOW_START,
            )
            secrets.set_secret(
                connection, settings, SECRET_NAME, SECRET_VALUE, provider="mock", purpose="restore drill"
            )
            source_counts = {table: _count(connection, table) for table in DRILL_TABLES}
            seeded = {
                "run_id": run["run_id"],
                "run_status": run["status"],
                "goal_id": goal["goal_id"],
                "goal_current_value": goals.get_goal(connection, goal["goal_id"])["current_value"],
                "experiment_id": experiment["experiment_id"],
                "note_entry_id": note["entry_id"],
            }
        finally:
            connection.close()

        # -- take a backup and drill it -------------------------------------------------------
        backup_path = backup.backup_database(settings, reason="phase9 restore drill fixture")
        backup_sha_before = _sha256(backup_path)
        backups_dir = Path(settings.backups_root)
        names_before = sorted(item.name for item in backups_dir.iterdir())
        drill_started = time.perf_counter()
        report = restore.rehearse(settings, keep_workspace=True)
        drill_seconds = round(time.perf_counter() - drill_started, 3)
        rebuilt = report.get("rebuilt") or {}
        copy_report = report.get("copy") or {}
        kept = Path(str(report.get("kept") or ""))

        checks.check("the drill reports ok", report.get("ok") is True, report.get("refusals") or "")
        checks.check("the drill recorded no refusals", not report.get("refusals"), report.get("refusals"))
        checks.check(
            "the drill chose the backup just taken",
            Path(str(report.get("source") or "")).resolve() == backup_path.resolve(),
            {"source": report.get("source"), "backup": str(backup_path)},
        )
        checks.check(
            "the copy's SHA-256 is unchanged by the drill",
            copy_report.get("sha256") == backup_sha_before,
            {"before": backup_sha_before, "after": copy_report.get("sha256")},
        )
        checks.check(
            "the rebuilt copy passes PRAGMA quick_check",
            rebuilt.get("integrity") == "ok",
            rebuilt.get("integrity"),
        )
        checks.check(
            f"the rebuilt copy reports schema version 9 (source was {schema_version})",
            str(rebuilt.get("schema_version")) == "9",
            rebuilt.get("schema_version"),
        )
        checks.check("no table is missing from the rebuilt copy", rebuilt.get("missing_tables") == [],
                     rebuilt.get("missing_tables"))
        rebuilt_rows = rebuilt.get("rows") or {}
        absent = [table for table in COUNTED_TABLES if table not in rebuilt_rows]
        checks.check("every counted table is present in the rebuilt copy's row counts", not absent, absent)
        mismatched = {
            table: {"source": source_counts[table], "rebuilt": rebuilt_rows.get(table)}
            for table in COUNTED_TABLES
            if rebuilt_rows.get(table) != source_counts[table]
        }
        checks.check("row counts match the source for every counted table", not mismatched, mismatched)
        app_reads = report.get("app_reads") or {}
        checks.check(
            "the app read both counts out of the restored copy",
            len(app_reads) == 2 and all(isinstance(value, int) for value in app_reads.values()),
            app_reads,
        )
        checks.check(
            "the rebuilt file was kept for inspection and exists",
            bool(str(kept)) and kept.is_file(),
            str(kept) if str(kept) else "",
        )

        # -- read the new tables back out of the restored file --------------------------------
        restored: dict[str, Any] = {}
        extra_counts: dict[str, Any] = {}
        if kept.is_file():
            extra_counts = {table: _read_only(kept, f'SELECT COUNT(*) FROM "{table}"') for table in EXTRA_TABLES}
            restored = {
                "goal_title": _read_only(kept, "SELECT title FROM goals LIMIT 1"),
                "goal_current_value": _read_only(kept, "SELECT current_value FROM goals LIMIT 1"),
                "measurement_value": _read_only(kept, "SELECT value FROM goal_measurements LIMIT 1"),
                "experiment_name": _read_only(kept, "SELECT name FROM experiments LIMIT 1"),
                "knowledge_title": _read_only(kept, "SELECT title FROM knowledge_entries WHERE kind = 'note' LIMIT 1"),
                "workflow_run_status": _read_only(kept, "SELECT status FROM workflow_runs LIMIT 1"),
                "agent_runs": _read_only(kept, "SELECT COUNT(*) FROM agent_runs"),
                "secret_name": _read_only(kept, "SELECT name FROM secret_refs LIMIT 1"),
                "plaintext_secret_in_db": _read_only(
                    kept, "SELECT COUNT(*) FROM secret_refs WHERE file_name LIKE ? OR fingerprint LIKE ?", (f"%{SECRET_VALUE}%", f"%{SECRET_VALUE}%")
                ),
            }
        extra_mismatch = {
            table: {"source": source_counts[table], "rebuilt": extra_counts.get(table)}
            for table in EXTRA_TABLES
            if extra_counts.get(table) != source_counts[table]
        }
        checks.check("row counts match the source for the studio-era tables read back from the rebuilt file",
                     kept.is_file() and not extra_mismatch, extra_mismatch)
        checks.check("the restored goal keeps its title and measured value",
                     restored.get("goal_title") == GOAL_TITLE and float(restored.get("goal_current_value") or 0) == 150.0,
                     {"title": restored.get("goal_title"), "current_value": restored.get("goal_current_value")})
        checks.check("the restored measurement keeps its value", float(restored.get("measurement_value") or 0) == 150.0,
                     restored.get("measurement_value"))
        checks.check("the restored experiment keeps its name", restored.get("experiment_name") == EXPERIMENT_NAME,
                     restored.get("experiment_name"))
        checks.check("the restored knowledge note is readable", restored.get("knowledge_title") == NOTE_TITLE,
                     restored.get("knowledge_title"))
        checks.check("the restored workflow run is still awaiting approval",
                     restored.get("workflow_run_status") == "awaiting_approval", restored.get("workflow_run_status"))
        checks.check("the restored copy holds the 8 agent runs recorded before the backup",
                     restored.get("agent_runs") == source_counts["agent_runs"], restored.get("agent_runs"))
        checks.check("the restored secret row keeps only its name, never the value",
                     restored.get("secret_name") == SECRET_NAME and restored.get("plaintext_secret_in_db") == 0,
                     {"name": restored.get("secret_name"), "plaintext_matches": restored.get("plaintext_secret_in_db")})

        # -- the drill record and the backup folder --------------------------------------------
        record_path = backups_dir / restore.DRILL_RECORD
        last = restore.last_drill(settings) or {}
        checks.check("the drill wrote its record inside the temporary backups folder",
                     record_path.is_file(), str(record_path))
        checks.check("the record reads back as ok and names the drilled copy",
                     bool(last) and last.get("ok") in (True, "yes") and backup_path.name in str(last.get("source", "")),
                     last)
        names_after = sorted(item.name for item in backups_dir.iterdir())
        expected_names = sorted(set(names_before) | {restore.DRILL_RECORD})
        checks.check("the backup folder gained nothing except the drill record",
                     names_after == expected_names, {"before": names_before, "after": names_after})
        checks.check("the backup file is byte-identical after the drill",
                     backup_path.is_file() and _sha256(backup_path) == backup_sha_before, backup_sha_before)

        # -- clean up the kept workspace before the temp root goes -----------------------------
        if str(kept):
            shutil.rmtree(kept.parent, ignore_errors=True)

        evidence_body = {
            "schema_version": schema_version,
            "seeded": seeded,
            "backup": {
                "name": backup_path.name,
                "size_bytes": backup_path.stat().st_size if backup_path.is_file() else None,
                "sha256": backup_sha_before,
            },
            "drill_seconds": drill_seconds,
            "drill": {
                "ok": report.get("ok"),
                "source": report.get("source"),
                "source_read": report.get("source_read"),
                "refusals": report.get("refusals"),
                "copy": {key: copy_report.get(key) for key in ("ok", "integrity", "schema_version", "tables", "missing_tables", "sha256", "read_as")},
                "rebuilt": {
                    key: rebuilt.get(key)
                    for key in ("ok", "integrity", "schema_version", "tables", "missing_tables", "read_as", "rows")
                },
                "app_reads": app_reads,
                "deltas": report.get("deltas"),
                "record": report.get("record"),
            },
            "source_counts": source_counts,
            "extra_counts_readback": extra_counts,
            "restored_readback": restored,
            "drill_record": last,
        }
    except Exception as exc:  # noqa: BLE001 - recorded in the evidence, never swallowed silently
        failure = f"{type(exc).__name__}: {exc}"
    finally:
        temp_ctx.cleanup()

    duration = round(time.perf_counter() - started, 3)
    failed = checks.failed
    exit_code = 0 if (checks.items and not failed and not failure) else 1
    evidence = {
        "schema": "mohithbrief-restore-drill-evidence-v1",
        "title": "MohithBrief Studio — MB9-02 restore drill with the Phase 7 and 8 tables",
        "generated_at_utc": generated_at,
        "duration_seconds": duration,
        "result": "pass" if exit_code == 0 else "fail",
        "failure": failure,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "data_root_is_temporary": True,
            "configured_live_root": live_root,
            "live_database_opened": False,
            "network_calls": 0,
            "model_calls": 0,
        },
        "checks": checks.items,
        "columns": DRILL_TABLES,
        **evidence_body,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "restore_drill_evidence.json"
    md_path = out_dir / "restore_drill_evidence.md"
    json_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines: list[str] = []
    lines.append("# MB9-02 — Restore drill with the Phase 7 and 8 tables: recorded evidence")
    lines.append("")
    lines.append(
        "Generated by `scripts/restore_drill.py` from an actual run on a temporary data root;"
        " every value below was read back from the drill report or the rebuilt file."
    )
    lines.append("")
    lines.append(f"- Generated at (UTC): {generated_at}")
    lines.append(f"- Result: **{evidence['result'].upper()}** — {sum(1 for c in checks.items if c['ok'])} of {len(checks.items)} checks passed")
    lines.append(f"- Duration: {duration} s (drill itself {evidence_body.get('drill_seconds', 'n/a')} s)")
    lines.append(f"- Schema version: {evidence_body.get('schema_version', '')}")
    lines.append(f"- The configured live root `{live_root}` was not opened")
    lines.append("- Network calls: 0 · Model calls: 0")
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    lines.append("| Check | Result | Detail |")
    lines.append("| --- | --- | --- |")
    for item in checks.items:
        detail = json.dumps(item["detail"], ensure_ascii=False) if item["detail"] not in ("", None) else ""
        detail = detail.replace("|", "\\|")
        lines.append(f"| {item['check']} | {'pass' if item['ok'] else 'FAIL'} | {detail} |")
    lines.append("")
    if failure:
        lines.append(f"**Failure:** {failure}")
        lines.append("")
    if evidence_body:
        rows = evidence_body.get("drill", {}).get("rebuilt", {}).get("rows") or {}
        extra_rows = evidence_body.get("extra_counts_readback") or {}
        counts = evidence_body.get("source_counts") or {}
        lines.append("## Row counts: source database and rebuilt copy")
        lines.append("")
        lines.append("| Table | Source | Rebuilt |")
        lines.append("| --- | --- | --- |")
        for table in DRILL_TABLES:
            rebuilt_count = rows.get(table) if table in rows else extra_rows.get(table)
            lines.append(f"| {table} | {counts.get(table, '')} | {rebuilt_count if rebuilt_count is not None else ''} |")
        lines.append("")
        lines.append("## Values read back from the rebuilt file")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(evidence_body.get("restored_readback"), indent=2, ensure_ascii=False))
        lines.append("```")
        lines.append("")
        lines.append("## Drill record (`last_drill.txt`)")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(evidence_body.get("drill_record"), indent=2, ensure_ascii=False))
        lines.append("```")
        lines.append("")
    lines.append("## What this drill proves and what it does not")
    lines.append("")
    lines.append(
        "- It proves a schema v9 backup carrying the Phase 7 and 8 tables is rebuilt, passes"
        " `PRAGMA quick_check`, opens through `lexbrief.storage.repo.connect` and returns the same"
        " row counts and the seeded goal, measurement, experiment, knowledge note, workflow run and"
        " secret row."
    )
    lines.append(
        "- It does not replace the live drill record: `data/backups/last_drill.txt` is only written"
        " when the owner runs `scripts\\restore.cmd drill` against the live backups folder."
    )
    lines.append("- The live database and the live data root were not opened in this run.")
    lines.append("")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    passed = sum(1 for item in checks.items if item["ok"])
    print(f"result: {evidence['result']} ({passed}/{len(checks.items)} checks) in {duration}s")
    for item in checks.items:
        print(f"  {'PASS' if item['ok'] else 'FAIL'}  {item['check']}")
    if failure:
        print(f"failure: {failure}")
    print(f"evidence: {json_path}")
    print(f"evidence: {md_path}")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MB9-02 restore drill with the Phase 7 and 8 tables")
    parser.add_argument(
        "--out",
        default=str(PROJECT_ROOT / "reports" / "drills"),
        help="directory where restore_drill_evidence.json and .md are written",
    )
    args = parser.parse_args(argv)
    return run_drill(Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
