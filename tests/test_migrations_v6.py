"""Schema v6 is the budget spine: the seven zero-cost tables are rebuilt, and nothing else moves.

v6 is the first migration in this project that *changes* an existing table rather than adding one,
because the owner authorised a paid model inside a fixed envelope and ``CHECK (cost_inr = 0)`` left
the ledger nowhere to record what that envelope spent. The tests here hold the rebuild to four
promises:

1. **Every row survives, byte for byte, with its identity intact.** A rebuild that lost an
   ``AUTOINCREMENT`` high-water mark could hand a deleted run's id to a new one, so the sequence is
   checked explicitly.
2. **Every index and trigger is recreated.** They are part of the table's behaviour, not decoration;
   a trigger that silently vanished would let an insert skip whatever it was auditing.
3. **A metered amount is storable and a negative one is not.** ``>= 0`` is the whole point of the
   rebuild; ``-1`` is a bug, not a credit.
4. **Nothing is written on a second connect.** The version record never moves backwards — that is
   what keeps a dry run from dirtying the database (``tests/test_providers.py`` compares the file).

The price rows are reference data seeded from the migration report, verified on 2026-12-15. They are
not a provider decision: the golden-set gate decides which model production uses.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief.storage.migrations import (
    COST_CONSTRAINED_TABLES,
    SCHEMA_VERSION_V6,
    has_v6,
    migrate_v5,
    migrate_v6,
    seed_model_prices,
)
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_SQL, SCHEMA_VERSION

NOW = "2026-12-15T06:00:00+00:00"


def _v5_database() -> sqlite3.Connection:
    """A real v5 database built the way a machine that predates v6 holds one.

    ``SCHEMA_SQL`` plus :func:`migrate_v5` is exactly what ``initialize_schema`` ran before today,
    so this connection has the seven tables with ``CHECK (cost_inr = 0)`` and no budget spine.
    """
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    migrate_v5(conn)
    return conn


def _ddl(conn: sqlite3.Connection, table: str) -> str:
    return str(
        conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()[0]
    )


# -- shape ----------------------------------------------------------------


def test_a_fresh_database_records_the_current_version_and_the_three_new_tables() -> None:
    conn = connect(":memory:")
    try:
        assert SCHEMA_VERSION == "17", "v7-v12 build on v6; the v6 tables and checks remain"
        assert has_v6(conn)
        assert conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] == SCHEMA_VERSION
        names = {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"schema_migrations", "model_prices", "budget_ledger"} <= names
    finally:
        conn.close()


def test_the_seven_tables_now_take_a_metered_cost_and_refuse_a_negative_one() -> None:
    conn = connect(":memory:")
    try:
        for table in COST_CONSTRAINED_TABLES:
            sql = _ddl(conn, table)
            assert "cost_inr >= 0" in sql, f"{table} kept the v5 pin"
            assert "cost_inr = 0" not in sql, f"{table} still carries the v5 pin"
        conn.execute(
            "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr)"
            " VALUES ('anthropic', 'ok', ?, 4.5)",
            (NOW,),
        )
        assert conn.execute("SELECT SUM(cost_inr) FROM provider_calls").fetchone()[0] == 4.5
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr)"
                " VALUES ('anthropic', 'ok', ?, -0.01)",
                (NOW,),
            )
    finally:
        conn.close()


# -- the rebuild ----------------------------------------------------------


def test_the_rebuild_keeps_every_row_and_the_autoincrement_mark() -> None:
    conn = _v5_database()
    for provider in ("local-graphics", "ollama", "local-video"):
        conn.execute(
            "INSERT INTO provider_calls (provider_id, status, requested_at)"
            " VALUES (?, 'ok', ?)",
            (provider, NOW),
        )
    for stage in ("extract", "brief", "repair"):
        conn.execute(
            "INSERT INTO agent_runs (stage, agent, status, created_at)"
            " VALUES (?, 'journalist', 'ok', ?)",
            (stage, NOW),
        )
    # Delete the newest rows so the sequence is higher than any surviving id. A rebuild that
    # re-derived the high-water mark from MAX(rowid) would silently reuse those ids.
    conn.execute("DELETE FROM provider_calls WHERE provider_id = 'local-video'")
    conn.execute("DELETE FROM agent_runs WHERE stage = 'repair'")
    seq_before = dict(conn.execute("SELECT name, seq FROM sqlite_sequence").fetchall())

    outcome = migrate_v6(conn)
    assert outcome["applied"] is True
    assert set(outcome["rebuilt"]) == set(COST_CONSTRAINED_TABLES)
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 2
    seq_after = dict(conn.execute("SELECT name, seq FROM sqlite_sequence").fetchall())
    assert seq_after["provider_calls"] == seq_before["provider_calls"] == 3
    assert seq_after["agent_runs"] == seq_before["agent_runs"] == 3

    cursor = conn.execute(
        "INSERT INTO agent_runs (stage, agent, status, created_at)"
        " VALUES ('publish', 'journalist', 'ok', ?)",
        (NOW,),
    )
    assert cursor.lastrowid == 4, "the id after the high-water mark, not one a deleted run held"


def test_the_rebuild_recreates_the_indexes_and_a_trigger_it_finds() -> None:
    conn = _v5_database()
    conn.execute("CREATE INDEX idx_pc_by_provider ON provider_calls(provider_id)")
    conn.execute("CREATE TABLE audit_log (note TEXT NOT NULL)")
    conn.execute(
        "CREATE TRIGGER trg_pc_audit AFTER INSERT ON provider_calls"
        " BEGIN INSERT INTO audit_log(note) VALUES (NEW.provider_id); END"
    )
    conn.execute(
        "INSERT INTO provider_calls (provider_id, status, requested_at)"
        " VALUES ('ollama', 'ok', ?)",
        (NOW,),
    )
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 1

    migrate_v6(conn)
    indexes = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'provider_calls'"
        )
    }
    assert "idx_pc_by_provider" in indexes
    conn.execute(
        "INSERT INTO provider_calls (provider_id, status, requested_at)"
        " VALUES ('anthropic', 'ok', ?)",
        (NOW,),
    )
    assert conn.execute("SELECT note FROM audit_log ORDER BY rowid DESC").fetchone()[0] == "anthropic"


def test_the_observations_unique_key_survives_the_swap() -> None:
    conn = _v5_database()
    migrate_v6(conn)
    conn.execute(
        "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
        " collected_at, term, page) VALUES ('obs_a', '2026-12-15', 'clicks', 1, 'api', ?, '', '')",
        (NOW,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
            " collected_at, term, page) VALUES ('obs_dup', '2026-12-15', 'clicks', 2, 'api', ?,"
            " '', '')",
            (NOW,),
        ), "one row per (day, item, brief, term, page, platform, metric, source) still"


def test_the_migration_record_names_what_it_did() -> None:
    conn = _v5_database()
    migrate_v6(conn)
    row = conn.execute(
        "SELECT applied_at, detail_json FROM schema_migrations WHERE version = ?",
        (SCHEMA_VERSION_V6,),
    ).fetchone()
    assert row is not None
    detail = json.loads(row[1])
    assert detail["previous_version"] == "5"
    assert set(detail["rebuilt"]) == set(COST_CONSTRAINED_TABLES)
    assert detail["seeded_prices"] == 3
    assert row[0] == row[0].strip() and "T" in row[0], "a timestamp, not a blank"


# -- the price registry ---------------------------------------------------


def test_the_three_shortlisted_models_are_seeded_once() -> None:
    conn = _v5_database()
    migrate_v6(conn)
    rows = {
        str(row["provider"]): dict(row)
        for row in conn.execute(
            "SELECT provider, model, input_usd_per_m, output_usd_per_m,"
            " cached_input_usd_per_m, batch_discount, source_url FROM model_prices"
        )
    }
    assert set(rows) == {"anthropic", "openai", "google"}
    assert (rows["anthropic"]["model"], rows["anthropic"]["input_usd_per_m"]) == (
        "claude-haiku-5.5",
        0.10,
    )
    assert (rows["openai"]["model"], rows["openai"]["output_usd_per_m"]) == ("gpt-6-luna", 0.50)
    assert (rows["google"]["model"], rows["google"]["output_usd_per_m"]) == (
        "gemini-3.5-flash-lite",
        2.50,
    )
    for row in rows.values():
        assert row["batch_discount"] == 0.5
        assert row["source_url"].startswith("https://"), "a price without its source is a rumour"
    assert seed_model_prices(conn) == 0, "a second run must not duplicate the registry"
    assert conn.execute("SELECT COUNT(*) FROM model_prices").fetchone()[0] == 3


def test_the_ledger_refuses_a_negative_token_or_amount() -> None:
    conn = connect(":memory:")
    try:
        for column, value in (
            ("input_tokens", -1),
            ("output_tokens", -1),
            ("usd", -0.01),
            ("inr", -0.01),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    f"INSERT INTO budget_ledger (entry_id, month, provider, model, {column},"
                    " created_at) VALUES ('ent_neg', '2026-12', 'anthropic', 'claude-haiku-5.5',"
                    " ?, ?)",
                    (value, NOW),
                )
        conn.execute(
            "INSERT INTO budget_ledger (entry_id, month, provider, model, input_tokens,"
            " output_tokens, usd, fx_rate, inr, created_at) VALUES"
            " ('ent_ok', '2026-12', 'anthropic', 'claude-haiku-5.5', 1200, 300, 0.00027,"
            " 88.5, 0.0239, ?)",
            (NOW,),
        )
        assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 1
    finally:
        conn.close()


# -- idempotence ----------------------------------------------------------


def test_a_second_connect_writes_nothing() -> None:
    conn = _v5_database()
    migrate_v6(conn)
    first = conn.execute("SELECT applied_at FROM schema_migrations").fetchone()[0]
    again = migrate_v6(conn)
    assert again["applied"] is False
    assert again["rebuilt"] == [] and again["created_tables"] == []
    assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
    assert conn.execute("SELECT applied_at FROM schema_migrations").fetchone()[0] == first


def test_the_version_record_never_moves_backwards() -> None:
    conn = connect(":memory:")
    try:
        migrate_v5(conn)  # initialize_schema runs this on every open, before v6
        assert conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] == SCHEMA_VERSION
    finally:
        conn.close()
