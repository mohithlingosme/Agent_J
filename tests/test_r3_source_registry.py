"""R3: shared source registry — tier, rights, health, coverage gaps (FR-009, FR-020, FR-031)."""

from __future__ import annotations

import json

import pytest

from lexbrief import source_registry as sr
from lexbrief.config import Settings
from lexbrief.storage.repo import connect


@pytest.fixture()
def env(monkeypatch, tmp_path):
    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(data_root / "raw"))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data_root / "lexbrief.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(data_root / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(data_root / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(data_root / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(data_root / "social"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(data_root / "media"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(data_root / "admin"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(data_root / "backups"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        from lexbrief.storage.schema import initialize_schema

        initialize_schema(connection)
        yield connection
    finally:
        connection.close()


def _audit_actions(connection) -> list[str]:
    return [
        str(row[0])
        for row in connection.execute(
            "SELECT action FROM audit_logs ORDER BY seq ASC"
        ).fetchall()
    ]


def test_catalog_sync_is_additive_and_reports_measured_shape(env) -> None:
    assert len(sr.CATALOG) == 18
    assert len(set(sr.catalog_ids())) == 18

    first = sr.sync_registry(env)
    assert len(first["added"]) == 18
    assert first["updated"] == []
    assert first["total"] == 18
    assert first["catalog"] == 18

    second = sr.sync_registry(env)
    assert second["added"] == []
    assert second["updated"] == []
    assert second["total"] == 18

    report = sr.registry_report(env)
    assert report["total"] == 18
    assert report["active"] == 18
    assert report["by_tier"] == {"A": 7, "B": 8, "C": 3}
    assert report["by_rights"]["manual_only"] == 5
    assert report["by_rights"]["unreviewed"] == 13
    assert report["rights_pending_review"] == 13
    assert len(report["fetchable"]) == 13
    assert sorted(report["manual_only"]) == [
        "ecourts",
        "egazette",
        "indiacode",
        "sansad",
        "supreme_court_india",
    ]


def test_coverage_reports_gaps_instead_of_papering_over_them(env) -> None:
    sr.sync_registry(env)
    coverage = sr.coverage_report(env)
    streams = coverage["streams"]
    assert streams["L"]["sources"] == 10
    assert streams["L"]["tier_a"] == 7
    assert streams["L"]["gaps"] == []
    assert streams["T"]["sources"] == 10
    assert streams["T"]["tier_a"] == 2
    assert streams["T"]["gaps"] == []
    assert streams["C"]["tier_a"] == 0
    assert "no Tier A primary-evidence source in this stream" in streams["C"]["gaps"]
    assert streams["W"]["sources"] == 0
    assert "no sources registered for this stream" in streams["W"]["gaps"]
    assert coverage["total_sources"] == 18
    assert "not proof" in coverage["note"]


def test_rights_decision_is_audited_and_survives_a_plain_resync(env) -> None:
    sr.sync_registry(env)
    updated = sr.set_rights(
        env,
        "livelaw",
        "permitted",
        robots_status="allowed",
        licence_note="owner reviewed public pages",
        retrieval_method="html",
    )
    assert updated["rights_status"] == "permitted"
    assert updated["robots_status"] == "allowed"
    assert updated["retrieval_method"] == "html"
    assert updated["licence_note"] == "owner reviewed public pages"

    actions = _audit_actions(env)
    assert actions.count("source.rights") == 1
    detail = json.loads(
        env.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'source.rights'"
        ).fetchone()[0]
    )
    assert detail["before"] == "unreviewed"
    assert detail["after"] == "permitted"
    assert detail["method_before"] == "html"
    assert detail["method_after"] == "html"

    plain = sr.sync_registry(env)
    assert plain["added"] == []
    assert plain["updated"] == []
    assert sr.get_source(env, "livelaw")["rights_status"] == "permitted"

    forced = sr.sync_registry(env, overwrite=True)
    assert len(forced["updated"]) == 18
    reset = sr.get_source(env, "livelaw")
    assert reset["rights_status"] == "unreviewed"
    assert reset["licence_note"] == ""


def test_validation_rejects_unknown_enums_and_unknown_sources(env) -> None:
    sr.sync_registry(env)
    with pytest.raises(ValueError):
        sr.upsert_source(env, "x1", name="X", authority_tier="D")
    with pytest.raises(ValueError):
        sr.upsert_source(env, "x2", name="X", rights_status="open")
    with pytest.raises(ValueError):
        sr.upsert_source(env, "x3", name="X", retrieval_method="ftp")
    with pytest.raises(ValueError):
        sr.upsert_source(env, "x4", name="X", streams="Z")
    with pytest.raises(LookupError):
        sr.set_rights(env, "no_such_source", "permitted")
    with pytest.raises(ValueError):
        sr.set_rights(env, "livelaw", "anything")
    with pytest.raises(ValueError):
        sr.set_rights(env, "livelaw", "permitted", robots_status="maybe")


def test_ensure_source_registers_unknown_names_as_tier_c_manual_only(env) -> None:
    live = sr.ensure_source(env, "livelaw")
    assert live["authority_tier"] == "B"
    assert live["retrieval_method"] == "html"

    placeholder = sr.ensure_source(env, "example_blog")
    assert placeholder["authority_tier"] == "C"
    assert placeholder["rights_status"] == "manual_only"
    assert placeholder["retrieval_method"] == "manual"
    assert placeholder["active"] is True
    report = sr.registry_report(env)
    assert "example_blog" not in report["fetchable"]
    assert "example_blog" in report["manual_only"]
    # Calling it again returns the same row instead of duplicating it.
    again = sr.ensure_source(env, "example_blog")
    assert again["source_id"] == "example_blog"
    assert env.execute("SELECT COUNT(*) FROM source_registry").fetchone()[0] == 2
    with pytest.raises(ValueError):
        sr.ensure_source(env, "  ")


def test_list_sources_filters_by_stream_tier_rights_and_active(env) -> None:
    sr.sync_registry(env)
    assert {row["source_id"] for row in sr.list_sources(env, stream="C")} == {
        "mint",
        "businessstandard",
        "inc42",
        "yourstory",
        "techcrunch",
    }
    tier_a = sr.list_sources(env, tier="A")
    assert len(tier_a) == 7
    assert all(row["authority_tier"] == "A" for row in tier_a)
    manual = sr.list_sources(env, rights="manual_only")
    assert len(manual) == 5
    assert all(row["retrieval_method"] == "manual" for row in manual)
    assert len(sr.list_sources(env, active=True)) == 18
    assert sr.list_sources(env, active=False) == []


def test_registry_report_joins_latest_source_health_when_present(env) -> None:
    sr.sync_registry(env)
    env.execute(
        """
        INSERT INTO source_health(source, checked_at, status, http_status, items, new_items, failures, detail)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("livelaw", "2026-12-17T08:00:00+00:00", "ok", 200, 5, 1, 0, "five items"),
    )
    env.execute(
        """
        INSERT INTO source_health(source, checked_at, status, http_status, items, new_items, failures, detail)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("livelaw", "2026-12-17T09:00:00+00:00", "degraded", 503, 0, 0, 2, "upstream error"),
    )
    env.commit()
    report = sr.registry_report(env)
    assert report["health_observed_count"] == 1
    observed = report["health_observed"][0]
    assert observed["source_id"] == "livelaw"
    assert observed["status"] == "degraded"
    assert observed["checked_at"] == "2026-12-17T09:00:00+00:00"
    assert "upstream error" in observed["detail"]


def test_cli_list_and_report_emit_json(env, capsys) -> None:
    assert sr.main(["sync"]) == 0
    capsys.readouterr()
    assert sr.main(["list", "--stream", "C", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 5
    assert sr.main(["coverage", "--json"]) == 0
    coverage = json.loads(capsys.readouterr().out)
    assert coverage["streams"]["W"]["gaps"]
