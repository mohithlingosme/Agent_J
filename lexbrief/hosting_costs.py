"""Hosting cost ledger against the separate INR 500 monthly line (R2, FR-070, spec §16.5).

The AI envelope in :mod:`lexbrief.budget` (INR 1,000) is deliberately not this ledger: the
spec puts hosting on its own INR 500 line so a model call can never consume the money that
keeps the site up. ``hosting_costs`` (schema v10) stores one row per actual or estimated
hosting charge -- compute, storage, egress, domain accrual, backup, add-on, other -- with
the vendor, the billing period, the source URL the price came from and whether the amount
is an estimate.

Two honesties are built in:

* **An empty ledger is not a zero bill.** A month with no rows reports ``spent_inr`` 0
  and says plainly that nothing has been entered, not that hosting is free.
* **Over the line is a warning, not a silent total.** When recorded spend exceeds the
  INR 500 line the report carries ``over_budget`` and a warning naming the overage; the
  CLI report exits non-zero so a monitor can see it. The ledger never stops a workflow
  and never buys anything: paying for a plan above the line is an owner decision (§28).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import uuid
from datetime import date, datetime, timezone
from typing import Any

from lexbrief.budget import HOSTING_INR, month_key
from lexbrief.sysinfo import utc_now

__all__ = [
    "BUDGET_INR",
    "CATEGORIES",
    "delete_cost",
    "history",
    "list_costs",
    "main",
    "month_report",
    "record_cost",
]

#: The hosting line from spec §16.5, kept beside the constant in :mod:`lexbrief.budget`.
BUDGET_INR = HOSTING_INR

CATEGORIES = ("compute", "storage", "egress", "domain", "backup", "addon", "other")

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

_COLUMNS = (
    "entry_id, month, category, vendor, description, amount_inr, billing_period,"
    " incurred_on, source_url, is_estimate, detail_json, created_at, updated_at"
)


def _month(value: Any, *, when: datetime | None = None) -> str:
    text = str(value or "").strip()
    if not text:
        return month_key(when)
    if not _MONTH_RE.match(text):
        raise ValueError(f"month must be YYYY-MM, not {text!r}")
    return text


def _category(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text not in CATEGORIES:
        raise ValueError(
            f"unknown hosting category {value!r}; use one of {', '.join(CATEGORIES)}"
        )
    return text


def _amount(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError("amount_inr must be a number")
    try:
        amount = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("amount_inr must be a number") from exc
    if not math.isfinite(amount):
        raise ValueError("amount_inr must be a finite number")
    if amount < 0:
        raise ValueError("amount_inr cannot be negative")
    return amount


def _source_url(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if not (lowered.startswith("https://") or lowered.startswith("http://")):
        raise ValueError("source_url must be an http(s) URL or empty")
    return text


def _incurred_on(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"incurred_on must be an ISO date, not {text!r}") from exc
    return text[:10]


def _moment(when: datetime | None) -> str:
    moment = when or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _view(row: Any) -> dict[str, Any]:
    data = dict(row)
    raw = data.pop("detail_json", "{}") or "{}"
    try:
        data["detail"] = json.loads(str(raw))
    except ValueError:
        data["detail"] = {}
    data["is_estimate"] = bool(data.get("is_estimate"))
    data["amount_inr"] = float(data.get("amount_inr") or 0.0)
    return data


def record_cost(
    connection: Any,
    *,
    category: str,
    amount_inr: float,
    month: str = "",
    vendor: str = "",
    description: str = "",
    billing_period: str = "",
    incurred_on: str = "",
    source_url: str = "",
    is_estimate: bool = False,
    detail: dict[str, Any] | None = None,
    actor: str = "owner",
    at: datetime | None = None,
    entry_id: str = "",
) -> dict[str, Any]:
    """Append one hosting charge (actual or estimate) and audit it."""
    key = _month(month, when=at)
    kind = _category(category)
    amount = _amount(amount_inr)
    url = _source_url(source_url)
    incurred = _incurred_on(incurred_on)
    moment = _moment(at)
    identifier = str(entry_id or "").strip() or f"hc_{uuid.uuid4().hex[:16]}"
    payload = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)
    connection.execute(
        """
        INSERT INTO hosting_costs (
            entry_id, month, category, vendor, description, amount_inr,
            billing_period, incurred_on, source_url, is_estimate, detail_json,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            identifier,
            key,
            kind,
            str(vendor or "").strip(),
            str(description or "").strip(),
            amount,
            str(billing_period or "").strip(),
            incurred,
            url,
            1 if is_estimate else 0,
            payload,
            moment,
            moment,
        ),
    )
    from lexbrief.studio import audit  # local import keeps the ledger import-light

    audit.record(
        connection,
        "hosting_cost.recorded",
        actor=str(actor or "owner"),
        entity_type="hosting_cost",
        entity_id=identifier,
        detail={
            "month": key,
            "category": kind,
            "vendor": str(vendor or "").strip(),
            "amount_inr": amount,
            "is_estimate": bool(is_estimate),
        },
    )
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM hosting_costs WHERE entry_id = ?", (identifier,)
    ).fetchone()
    return _view(row)


def delete_cost(connection: Any, entry_id: str, *, actor: str = "owner") -> dict[str, Any]:
    """Remove one recorded charge (a mistake, not a payment reversal) and audit it."""
    identifier = str(entry_id or "").strip()
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM hosting_costs WHERE entry_id = ?", (identifier,)
    ).fetchone()
    if row is None:
        raise LookupError(f"no hosting cost entry {identifier!r}")
    removed = _view(row)
    connection.execute("DELETE FROM hosting_costs WHERE entry_id = ?", (identifier,))
    from lexbrief.studio import audit

    audit.record(
        connection,
        "hosting_cost.deleted",
        actor=str(actor or "owner"),
        entity_type="hosting_cost",
        entity_id=identifier,
        detail={
            "month": removed["month"],
            "category": removed["category"],
            "amount_inr": removed["amount_inr"],
        },
    )
    return removed


def list_costs(
    connection: Any,
    *,
    month: str = "",
    category: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Recorded charges, newest month first; filterable by month and category."""
    clauses: list[str] = []
    params: list[Any] = []
    if str(month or "").strip():
        clauses.append("month = ?")
        params.append(_month(month))
    if str(category or "").strip():
        clauses.append("category = ?")
        params.append(_category(category))
    query = f"SELECT {_COLUMNS} FROM hosting_costs"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY month DESC, incurred_on DESC, created_at DESC, entry_id LIMIT ?"
    params.append(max(1, int(limit)))
    return [_view(row) for row in connection.execute(query, params).fetchall()]


def month_report(
    connection: Any,
    *,
    month: str = "",
    budget_inr: float = BUDGET_INR,
    now: datetime | None = None,
) -> dict[str, Any]:
    """One month's hosting spend against the INR 500 line, with an honest state."""
    key = _month(month, when=now)
    budget = _amount(budget_inr)
    rows = connection.execute(
        "SELECT category, COALESCE(SUM(amount_inr), 0), COALESCE(SUM(CASE WHEN is_estimate = 1"
        " THEN amount_inr ELSE 0 END), 0), COUNT(*)"
        " FROM hosting_costs WHERE month = ? GROUP BY category",
        (key,),
    ).fetchall()
    by_category = {name: 0.0 for name in CATEGORIES}
    entries = 0
    estimate_inr = 0.0
    spent = 0.0
    for row in rows:
        name = str(row[0])
        total = float(row[1] or 0.0)
        by_category[name] = total
        spent += total
        estimate_inr += float(row[2] or 0.0)
        entries += int(row[3] or 0)
    if budget <= 0:
        raise ValueError("budget_inr must be greater than zero")
    over = spent > budget + 1e-9
    remaining = budget - spent
    if over:
        state = "over_budget"
        warning = (
            f"hosting spend INR {spent:.2f} for {key} exceeds the INR {budget:.0f} monthly line"
            f" by INR {spent - budget:.2f}; any plan above the line needs the owner's explicit"
            " approval, otherwise use a reduced honest architecture"
        )
        note = ""
    else:
        state = "within_budget"
        warning = ""
        note = (
            ""
            if entries
            else f"no hosting costs recorded for {key}: nothing has been entered, which is not"
            " the same as hosting being free"
        )
    return {
        "month": key,
        "currency": "INR",
        "budget_inr": budget,
        "spent_inr": spent,
        "remaining_inr": remaining,
        "over_budget": over,
        "over_budget_inr": max(0.0, spent - budget),
        "utilization_pct": (spent / budget * 100.0) if budget else 0.0,
        "entries": entries,
        "estimate_inr": estimate_inr,
        "verified_inr": spent - estimate_inr,
        "by_category": by_category,
        "state": state,
        "warning": warning,
        "note": note,
        "recorded": bool(entries),
        "separate_from_ai_budget": True,
        "budget_source": "spec §16.5: hosting budget INR 500/month, separate from the AI envelope",
    }


def history(
    connection: Any, *, months: int = 6, budget_inr: float = BUDGET_INR, now: datetime | None = None
) -> dict[str, Any]:
    """Recent months' recorded hosting totals, newest first, for a health view."""
    key = month_key(now)
    year, mon = int(key[:4]), int(key[5:7])
    keys: list[str] = []
    for _ in range(max(1, int(months))):
        keys.append(f"{year:04d}-{mon:02d}")
        mon -= 1
        if mon == 0:
            mon = 12
            year -= 1
    reports = [month_report(connection, month=item, budget_inr=budget_inr) for item in keys]
    return {
        "month": key,
        "budget_inr": float(budget_inr),
        "current": reports[0],
        "months": [
            {
                "month": item["month"],
                "spent_inr": item["spent_inr"],
                "entries": item["entries"],
                "state": item["state"],
            }
            for item in reports
        ],
    }


# -- command line ------------------------------------------------------------


def _print_human(command: str, result: Any) -> None:
    if command == "record":
        print(
            f"hosting record: {result['entry_id']} {result['month']} {result['category']} "
            f"INR {result['amount_inr']:.2f}{' (estimate)' if result['is_estimate'] else ''}"
        )
    elif command == "list":
        print(f"hosting list: {len(result)} entries")
        for item in result:
            print(
                f"  {item['entry_id']} {item['month']} {item['category']:8s} "
                f"INR {item['amount_inr']:.2f} {item['vendor']}"
            )
    else:
        print(
            f"hosting report {result['month']}: INR {result['spent_inr']:.2f} of "
            f"INR {result['budget_inr']:.2f} ({result['entries']} entries) {result['state']}"
        )
        if result["warning"]:
            print(f"  warning: {result['warning']}")
        if result["note"]:
            print(f"  note: {result['note']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexbrief.hosting_costs",
        description="Hosting cost ledger against the separate INR 500 monthly line (FR-070).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    record_cmd = sub.add_parser("record", help="record one hosting charge or estimate")
    record_cmd.add_argument("--category", required=True, choices=CATEGORIES)
    record_cmd.add_argument("--amount-inr", required=True, type=float)
    record_cmd.add_argument("--month", default="", help="YYYY-MM (default: current IST month)")
    record_cmd.add_argument("--vendor", default="")
    record_cmd.add_argument("--description", default="")
    record_cmd.add_argument("--billing-period", default="")
    record_cmd.add_argument("--incurred-on", default="")
    record_cmd.add_argument("--source-url", default="")
    record_cmd.add_argument("--estimate", action="store_true")
    record_cmd.add_argument("--actor", default="owner")
    record_cmd.add_argument("--json", action="store_true")

    list_cmd = sub.add_parser("list", help="list recorded hosting charges")
    list_cmd.add_argument("--month", default="")
    list_cmd.add_argument("--category", default="")
    list_cmd.add_argument("--json", action="store_true")

    report_cmd = sub.add_parser("report", help="report one month against the INR 500 line")
    report_cmd.add_argument("--month", default="")
    report_cmd.add_argument("--budget-inr", type=float, default=BUDGET_INR)
    report_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        try:
            if args.command == "record":
                result: Any = record_cost(
                    connection,
                    category=args.category,
                    amount_inr=args.amount_inr,
                    month=args.month,
                    vendor=args.vendor,
                    description=args.description,
                    billing_period=args.billing_period,
                    incurred_on=args.incurred_on,
                    source_url=args.source_url,
                    is_estimate=args.estimate,
                    actor=args.actor,
                )
            elif args.command == "list":
                result = list_costs(
                    connection, month=args.month, category=args.category
                )
            else:
                result = month_report(
                    connection, month=args.month, budget_inr=args.budget_inr
                )
        except (ValueError, LookupError) as exc:
            print(f"lexbrief-hosting: {exc}", file=sys.stderr)
            return 2
    finally:
        connection.close()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, default=str))
    else:
        _print_human(args.command, result)
    if args.command == "report" and result.get("over_budget"):
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main(sys.argv[1:]))
