"""R2: hosting cost ledger against the separate INR 500 line (FR-070, spec §16.5).

Every test runs on a temporary database under pytest's tmp_path; the live database is never
opened.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from lexbrief import budget, hosting_costs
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
        yield connection
    finally:
        connection.close()


def test_empty_month_reports_zero_without_claiming_hosting_is_free(env) -> None:
    report = hosting_costs.month_report(env, month="2026-12")
    assert report["spent_inr"] == 0.0
    assert report["entries"] == 0
    assert report["recorded"] is False
    assert report["state"] == "within_budget"
    assert report["over_budget"] is False
    assert "not the same as hosting being free" in report["note"]
    assert report["separate_from_ai_budget"] is True


def test_record_list_and_report_within_budget(env) -> None:
    first = hosting_costs.record_cost(
        env,
        category="compute",
        amount_inr=120.5,
        month="2026-12",
        vendor="example-vm",
        description="small worker instance",
        billing_period="2026-12",
        incurred_on="2026-12-05",
        source_url="https://example.com/pricing",
        is_estimate=False,
    )
    assert first["entry_id"].startswith("hc_")
    assert first["amount_inr"] == 120.5
    assert first["is_estimate"] is False
    assert first["source_url"] == "https://example.com/pricing"

    hosting_costs.record_cost(
        env,
        category="domain",
        amount_inr=75.0,
        month="2026-12",
        vendor="registrar",
        is_estimate=True,
        detail={"note": "monthly accrual of annual fee"},
    )
    rows = hosting_costs.list_costs(env, month="2026-12")
    assert len(rows) == 2
    assert hosting_costs.list_costs(env, month="2026-12", category="domain")[0][
        "detail"
    ] == {"note": "monthly accrual of annual fee"}

    report = hosting_costs.month_report(env, month="2026-12")
    assert report["spent_inr"] == pytest.approx(195.5)
    assert report["remaining_inr"] == pytest.approx(304.5)
    assert report["entries"] == 2
    assert report["by_category"]["compute"] == pytest.approx(120.5)
    assert report["by_category"]["domain"] == pytest.approx(75.0)
    assert report["by_category"]["storage"] == 0.0
    assert report["estimate_inr"] == pytest.approx(75.0)
    assert report["verified_inr"] == pytest.approx(120.5)
    assert report["state"] == "within_budget"
    assert report["warning"] == ""
    assert report["note"] == ""
    assert report["recorded"] is True

    actions = [
        row[0]
        for row in env.execute(
            "SELECT action FROM audit_logs WHERE entity_type = 'hosting_cost' ORDER BY seq"
        ).fetchall()
    ]
    assert actions == ["hosting_cost.recorded", "hosting_cost.recorded"]


def test_spend_above_the_inr_500_line_produces_a_warning(env) -> None:
    hosting_costs.record_cost(
        env, category="compute", amount_inr=450.0, month="2026-12", vendor="vm"
    )
    hosting_costs.record_cost(
        env, category="storage", amount_inr=170.0, month="2026-12", vendor="bucket"
    )
    report = hosting_costs.month_report(env, month="2026-12")
    assert report["spent_inr"] == pytest.approx(620.0)
    assert report["over_budget"] is True
    assert report["over_budget_inr"] == pytest.approx(120.0)
    assert report["remaining_inr"] == pytest.approx(-120.0)
    assert report["state"] == "over_budget"
    assert "exceeds the INR 500 monthly line by INR 120.00" in report["warning"]
    assert "owner" in report["warning"]

    # Exactly on the line is within, not over.
    hosting_costs.delete_cost(env, hosting_costs.list_costs(env, category="storage")[0]["entry_id"])
    hosting_costs.record_cost(
        env, category="storage", amount_inr=50.0, month="2026-12", vendor="bucket"
    )
    on_line = hosting_costs.month_report(env, month="2026-12")
    assert on_line["spent_inr"] == pytest.approx(500.0)
    assert on_line["over_budget"] is False
    assert on_line["state"] == "within_budget"


def test_record_validates_category_amount_month_and_urls(env) -> None:
    with pytest.raises(ValueError, match="unknown hosting category"):
        hosting_costs.record_cost(env, category="coffee", amount_inr=10.0, month="2026-12")
    with pytest.raises(ValueError, match="negative"):
        hosting_costs.record_cost(env, category="compute", amount_inr=-1.0, month="2026-12")
    with pytest.raises(ValueError, match="finite"):
        hosting_costs.record_cost(env, category="compute", amount_inr=float("nan"), month="2026-12")
    with pytest.raises(ValueError, match="number"):
        hosting_costs.record_cost(env, category="compute", amount_inr=True, month="2026-12")
    with pytest.raises(ValueError, match="YYYY-MM"):
        hosting_costs.record_cost(env, category="compute", amount_inr=10.0, month="December")
    with pytest.raises(ValueError, match="http"):
        hosting_costs.record_cost(
            env, category="compute", amount_inr=10.0, month="2026-12", source_url="ftp://x"
        )
    with pytest.raises(ValueError, match="ISO date"):
        hosting_costs.record_cost(
            env, category="compute", amount_inr=10.0, month="2026-12", incurred_on="yesterday"
        )
    assert env.execute("SELECT COUNT(*) FROM hosting_costs").fetchone()[0] == 0


def test_month_defaults_to_the_ist_calendar_month(env) -> None:
    # 2026-11-30T20:00Z is 2026-12-01 01:30 IST, so the charge belongs to December.
    entry = hosting_costs.record_cost(
        env,
        category="other",
        amount_inr=5.0,
        at=datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc),
    )
    assert entry["month"] == "2026-12"
    assert hosting_costs.month_report(env, month="2026-11")["entries"] == 0


def test_hosting_ledger_is_separate_from_the_ai_budget(env) -> None:
    hosting_costs.record_cost(env, category="compute", amount_inr=480.0, month="2026-12")
    assert budget.month_spend(env, month="2026-12")["inr"] == 0.0
    hosting = hosting_costs.month_report(env, month="2026-12")
    assert hosting["spent_inr"] == pytest.approx(480.0)
    # The AI decision is untouched by hosting spend: it only reads budget_ledger.
    decision = budget.decide(env, estimated_inr=10.0, actor="automation", month="2026-12")
    assert decision.allowed is True
    assert decision.state == budget.ALLOW
    assert decision.spent_inr == 0.0


def test_history_lists_recent_months_newest_first(env) -> None:
    hosting_costs.record_cost(env, category="compute", amount_inr=10.0, month="2026-10")
    hosting_costs.record_cost(env, category="compute", amount_inr=20.0, month="2026-12")
    summary = hosting_costs.history(
        env, months=3, now=datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
    )
    assert summary["month"] == "2026-12"
    assert [item["month"] for item in summary["months"]] == [
        "2026-12",
        "2026-11",
        "2026-10",
    ]
    assert summary["months"][0]["spent_inr"] == pytest.approx(20.0)
    assert summary["months"][1]["entries"] == 0
    assert summary["months"][2]["spent_inr"] == pytest.approx(10.0)
    assert summary["current"]["spent_inr"] == pytest.approx(20.0)


def test_delete_unknown_entry_raises_and_known_entry_is_audited(env) -> None:
    with pytest.raises(LookupError):
        hosting_costs.delete_cost(env, "hc_missing")
    entry = hosting_costs.record_cost(
        env, category="backup", amount_inr=15.0, month="2026-12", vendor="store"
    )
    removed = hosting_costs.delete_cost(env, entry["entry_id"])
    assert removed["amount_inr"] == 15.0
    assert hosting_costs.month_report(env, month="2026-12")["entries"] == 0
    actions = [
        row[0]
        for row in env.execute(
            "SELECT action FROM audit_logs WHERE entity_type = 'hosting_cost' ORDER BY seq"
        ).fetchall()
    ]
    assert actions == ["hosting_cost.recorded", "hosting_cost.deleted"]


def test_cli_record_list_and_report(env, capsys) -> None:
    code = hosting_costs.main(
        [
            "record",
            "--category",
            "compute",
            "--amount-inr",
            "520",
            "--month",
            "2026-12",
            "--vendor",
            "example-vm",
            "--source-url",
            "https://example.com/pricing",
            "--json",
        ]
    )
    assert code == 0
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["amount_inr"] == 520.0

    assert hosting_costs.main(["list", "--month", "2026-12", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["vendor"] == "example-vm"

    # A month over the INR 500 line exits non-zero so a monitor sees it.
    assert hosting_costs.main(["report", "--month", "2026-12", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["over_budget"] is True
    assert report["spent_inr"] == pytest.approx(520.0)

    assert hosting_costs.main(["report", "--month", "2026-11", "--json"]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["entries"] == 0

    with pytest.raises(SystemExit) as excinfo:
        hosting_costs.main(["record", "--category", "nope", "--amount-inr", "1"])
    assert excinfo.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
    assert hosting_costs.main(
        ["record", "--category", "compute", "--amount-inr", "-5", "--month", "2026-12"]
    ) == 2
    assert "negative" in capsys.readouterr().err
