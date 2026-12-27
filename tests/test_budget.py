"""The budget arithmetic: stored prices, IST months, cached and batch rates, and the stop.

These tests are the part of the paid path that can be proven without a network, a credential or a
rupee: given a price row and a token count, the arithmetic is fixed; given a ledger and an actor,
the answer is one of three states with the numbers that produced it. What they do *not* prove is
that a provider would bill the same amount — no test can — which is exactly why the price rows
carry the vendor's URL and the date they were read.

The scale used here is the one in the migration report: about 0.844M input and 0.144M output tokens
a month, which the report priced at roughly Rs 14 on the cheapest shortlisted model.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

import lexbrief.budget as budget
from lexbrief.storage.repo import connect

NOW = datetime(2026, 12, 15, 6, 0, tzinfo=timezone.utc)


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def _spend(conn, inr: float, *, month: str = "2026-12", provider: str = "anthropic") -> None:
    """Put a spend figure in the ledger without going through the price table."""
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, usd, fx_rate, inr,"
        " created_at) VALUES (?, ?, ?, 'claude-haiku-5.5', ?, 88.5, ?, ?)",
        (
            f"led_seed_{uuid.uuid4().hex[:12]}",
            month,
            provider,
            inr / 88.5,
            inr,
            NOW.isoformat(),
        ),
    )


# -- prices ---------------------------------------------------------------


def test_the_seeded_prices_are_the_ones_the_report_verified(conn) -> None:
    haiku = budget.price_for(conn, "anthropic", "claude-haiku-5.5", on=NOW)
    assert (haiku["input_usd_per_m"], haiku["output_usd_per_m"]) == (0.10, 0.50)
    assert haiku["cached_input_usd_per_m"] == 0.01
    assert haiku["source_url"].startswith("https://")


def test_an_unpriced_model_is_refused_rather_than_charged_at_zero(conn) -> None:
    with pytest.raises(budget.BudgetError) as caught:
        budget.price_for(conn, "anthropic", "claude-opus-9", on=NOW)
    assert caught.value.kind == "unknown_price"
    with pytest.raises(budget.BudgetError):
        budget.cost_usd(
            {"input_usd_per_m": 0, "output_usd_per_m": 0, "cached_input_usd_per_m": 0,
             "batch_discount": 0},
            input_tokens=-1,
            output_tokens=0,
        )


def test_the_report_scale_costs_about_fourteen_rupees_on_the_cheapest_model(conn) -> None:
    price = budget.price_for(conn, "anthropic", "claude-haiku-5.5", on=NOW)
    usd = budget.cost_usd(price, input_tokens=844_000, output_tokens=144_000)
    assert usd == pytest.approx(0.1564, abs=1e-6)
    assert usd * 88.5 == pytest.approx(13.84, abs=0.02)

    gemini = budget.price_for(conn, "google", "gemini-3.5-flash-lite", on=NOW)
    dearer = budget.cost_usd(gemini, input_tokens=844_000, output_tokens=144_000)
    assert dearer > usd * 3, "the shortlist spans an order of magnitude, which is why the gate matters"


def test_cached_tokens_and_a_batch_are_billed_at_their_own_rates(conn) -> None:
    price = budget.price_for(conn, "anthropic", "claude-haiku-5.5", on=NOW)
    plain = budget.cost_usd(price, input_tokens=1_000, output_tokens=100, cached_tokens=400)
    expected = (600 * 0.10 + 400 * 0.01 + 100 * 0.50) / 1_000_000
    assert plain == pytest.approx(expected, abs=1e-12)
    batched = budget.cost_usd(
        price, input_tokens=1_000, output_tokens=100, cached_tokens=400, batch=True
    )
    assert batched == pytest.approx(expected * 0.5, abs=1e-12)
    with pytest.raises(budget.BudgetError) as caught:
        budget.cost_usd(price, input_tokens=10, output_tokens=0, cached_tokens=11)
    assert caught.value.kind == "bad_tokens"


# -- the month ------------------------------------------------------------


def test_the_month_is_the_ist_calendar_month(conn) -> None:
    assert budget.month_key(datetime(2026, 12, 31, 18, 29, tzinfo=timezone.utc)) == "2026-12"
    assert budget.month_key(datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc)) == "2027-01"
    entry = budget.record_usage(
        conn,
        provider="anthropic",
        model="claude-haiku-5.5",
        input_tokens=1_000,
        output_tokens=100,
        fx_inr_per_usd=88.5,
        at=datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc),
    )
    assert entry["month"] == "2027-01", "00:30 IST on 1 January is January's charge"


def test_a_recorded_call_carries_the_price_row_and_both_currencies(conn) -> None:
    entry = budget.record_usage(
        conn,
        provider="anthropic",
        model="claude-haiku-5.5",
        input_tokens=844_000,
        output_tokens=144_000,
        fx_inr_per_usd=88.5,
        workflow="brief",
        endpoint="messages",
        at=NOW,
    )
    stored = dict(conn.execute("SELECT * FROM budget_ledger WHERE entry_id = ?", (entry["entry_id"],)).fetchone())
    assert stored["month"] == "2026-12"
    assert stored["usd"] == pytest.approx(0.1564, abs=1e-6)
    assert stored["inr"] == pytest.approx(13.84, abs=0.02)
    assert stored["price_id"] == budget.price_for(conn, "anthropic", "claude-haiku-5.5", on=NOW)["price_id"]
    assert budget.month_spend(conn) == {
        "month": "2026-12",
        "inr": pytest.approx(13.84, abs=0.02),
        "usd": pytest.approx(0.1564, abs=1e-6),
        "calls": 1,
    }


def test_a_bad_rate_or_token_count_never_reaches_the_ledger(conn) -> None:
    for kwargs, kind in (
        ({"fx_inr_per_usd": 0}, "bad_fx"),
        ({"fx_inr_per_usd": -1}, "bad_fx"),
        ({"fx_inr_per_usd": 88.5, "input_tokens": -1}, "bad_tokens"),
        ({"fx_inr_per_usd": 88.5, "cached_tokens": 9_999}, "bad_tokens"),
    ):
        payload = {
            "provider": "anthropic",
            "model": "claude-haiku-5.5",
            "input_tokens": 100,
            "output_tokens": 10,
            "at": NOW,
            **kwargs,
        }
        with pytest.raises(budget.BudgetError) as caught:
            budget.record_usage(conn, **payload)
        assert caught.value.kind == kind
    assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0


# -- the stop -------------------------------------------------------------


def test_automation_is_warned_at_640_and_stopped_at_800(conn) -> None:
    low = budget.decide(conn, estimated_inr=14.0, actor="automation", month="2026-12")
    assert low.allowed and low.state == budget.ALLOW
    assert low.ceiling_inr == 800.0 and low.remaining_inr == 800.0

    _spend(conn, 650.0)
    warned = budget.decide(conn, estimated_inr=10.0, actor="automation", month="2026-12")
    assert warned.allowed and warned.state == budget.WARN
    assert warned.spent_inr == pytest.approx(650.0)

    stopped = budget.decide(conn, estimated_inr=150.0, actor="automation", month="2026-12")
    assert not stopped.allowed and stopped.state == budget.REFUSE
    assert "owner-approved action" in stopped.reason

    at_the_line = budget.decide(conn, estimated_inr=150.0, actor="owner", month="2026-12")
    assert at_the_line.allowed and at_the_line.state == budget.WARN
    assert at_the_line.ceiling_inr == 1000.0


def test_the_owner_reserve_is_the_only_way_past_800_and_1000_is_the_wall(conn) -> None:
    _spend(conn, 900.0)
    inside = budget.decide(conn, estimated_inr=50.0, actor="owner", month="2026-12")
    assert inside.allowed and inside.state == budget.WARN
    stopped = budget.decide(conn, estimated_inr=100.0, actor="owner", month="2026-12")
    assert not stopped.allowed and stopped.state == budget.REFUSE

    automation = budget.decide(conn, estimated_inr=0.01, actor="automation", month="2026-12")
    assert not automation.allowed, "900 already sits in the reserve automation cannot touch"


def test_an_unknown_actor_or_negative_estimate_is_an_error_not_a_decision(conn) -> None:
    with pytest.raises(budget.BudgetError) as caught:
        budget.decide(conn, actor="cron")
    assert caught.value.kind == "bad_actor"
    with pytest.raises(budget.BudgetError) as caught:
        budget.decide(conn, estimated_inr=-1)
    assert caught.value.kind == "bad_amount"


def test_spend_is_per_month(conn) -> None:
    _spend(conn, 300.0, month="2026-11")
    _spend(conn, 40.0, month="2026-12")
    assert budget.month_spend(conn, month="2026-11")["inr"] == pytest.approx(300.0)
    assert budget.month_spend(conn, month="2026-12")["inr"] == pytest.approx(40.0)
    assert budget.decide(conn, estimated_inr=10.0, actor="automation", month="2026-12").allowed
