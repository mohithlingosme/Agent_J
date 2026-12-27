"""The monthly model budget: what it costs, what is left, and who may spend it.

This module is the arithmetic half of the owner's envelope. It does not talk to a provider, it does
not decide which model production uses, and it does not enable anything: :mod:`lexbrief.policy`
still refuses every paid host, so today every call this module could price is zero. What it does is
make the paid path *auditable before it exists*:

* **Prices live in the database, never in code.** ``model_prices`` holds USD per million tokens
  read from the vendor's own page on a stated date, with the source URL beside them. A price that
  is not in that table cannot be charged, because :func:`cost_usd` refuses to guess: an invented
  rate is the one error this ledger could never detect later.
* **The month is the owner's calendar month, in IST.** A charge at 00:30 IST on the first belongs to
  the new month, not the old one in UTC.
* **A cached token is cheaper, and a batch is cheaper still.** The three vendors on the short list
  all publish a cached-input rate and a 50% batch discount; both are applied here rather than
  rounded away, because the difference between ₹14 and ₹108 a month is exactly this arithmetic.
* **The hard stop is a refusal, not a warning.** Automation may spend up to
  :data:`AUTOMATION_STOP_INR`; the INR 200 between that and :data:`BUDGET_INR` is the owner's
  reserve and only an owner-approved action may enter it. This module answers that question;
  the caller is what must obey the answer.

The envelope, as the owner set it:

===============  =========================================================
``BUDGET_INR``   the whole monthly AI allowance
``WARN_INR``     the first warning — a call above this is reported, not stopped
``AUTOMATION_STOP_INR``  where automation stops and the reserve begins
``OWNER_RESERVE_INR``    the part only the owner may authorise
===============  =========================================================

Hosting has its own INR 500 line and is deliberately not part of this envelope: a model call must
never be able to consume the money that keeps the site up.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

BUDGET_INR = 1000.0
WARN_INR = 640.0
AUTOMATION_STOP_INR = 800.0
OWNER_RESERVE_INR = 200.0
HOSTING_INR = 500.0

#: IST is a fixed +05:30 with no daylight saving, so a fixed offset is exactly right and does not
#: need the ``tzdata`` package that ``zoneinfo`` wants on a Windows host.
IST = timezone(timedelta(hours=5, minutes=30))

ACTORS = ("automation", "owner")

#: States :func:`decide` can return. ``owner`` is not a refusal: it says the request is inside the
#: owner's reserve, which only an owner-approved action may draw on.
ALLOW = "allow"
WARN = "warn"
REFUSE = "refuse"


class BudgetError(RuntimeError):
    """A budget question that cannot be answered honestly (no price, bad tokens, bad amount)."""

    def __init__(self, message: str, *, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


def month_key(when: datetime | None = None) -> str:
    """The IST calendar month as ``YYYY-MM``."""
    moment = when or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).strftime("%Y-%m")


def _as_date(value: str | date | datetime | None) -> str:
    """An ISO date (``YYYY-MM-DD``) for a price lookup, from whatever the caller holds."""
    if value is None:
        return datetime.now(timezone.utc).astimezone(IST).date().isoformat()
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.astimezone(IST).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return datetime.now(timezone.utc).astimezone(IST).date().isoformat()
    return text[:10]


def price_for(
    connection: Any, provider: str, model: str, *, on: str | date | datetime | None = None
) -> dict[str, Any]:
    """The newest price row that was effective on ``on`` for this provider and model.

    Refusing is the point: a ledger that priced an unknown model at zero would understate every
    later month, and the owner would read a spend figure that is too small rather than an error he
    can act on.
    """
    day = _as_date(on)
    row = connection.execute(
        """
        SELECT price_id, provider, model, input_usd_per_m, output_usd_per_m,
               cached_input_usd_per_m, batch_discount, effective_from, source_url
          FROM model_prices
         WHERE provider = ? AND model = ? AND effective_from <= ?
         ORDER BY effective_from DESC, created_at DESC
         LIMIT 1
        """,
        (provider, model, day),
    ).fetchone()
    if row is None:
        raise BudgetError(
            f"no price for {provider}/{model} effective on {day}; add it to model_prices first",
            kind="unknown_price",
        )
    return dict(row)


def _check_tokens(input_tokens: int, output_tokens: int, cached_tokens: int) -> None:
    if min(input_tokens, output_tokens, cached_tokens) < 0:
        raise BudgetError("token counts cannot be negative", kind="bad_tokens")
    if cached_tokens > input_tokens:
        raise BudgetError(
            "cached tokens are a subset of input tokens, so they cannot exceed them",
            kind="bad_tokens",
        )


def cost_usd(
    price: dict[str, Any],
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    batch: bool = False,
) -> float:
    """USD for one call at a stored price.

    ``cached_tokens`` are billed at the cached-input rate and removed from the ordinary input
    count, because a vendor charges them once, not twice. ``batch`` applies the stored batch
    discount to the whole call, which is how all three shortlisted vendors bill batch work.
    """
    _check_tokens(input_tokens, output_tokens, cached_tokens)
    fresh_input = input_tokens - cached_tokens
    usd = (
        fresh_input * float(price["input_usd_per_m"])
        + cached_tokens * float(price["cached_input_usd_per_m"])
        + output_tokens * float(price["output_usd_per_m"])
    ) / 1_000_000.0
    if batch:
        usd *= 1.0 - float(price["batch_discount"])
    return usd


def month_spend(connection: Any, *, month: str | None = None) -> dict[str, Any]:
    """What the ledger holds for one IST month: INR, USD, and how many entries."""
    key = month or month_key()
    row = connection.execute(
        "SELECT COALESCE(SUM(inr), 0), COALESCE(SUM(usd), 0), COUNT(*)"
        " FROM budget_ledger WHERE month = ?",
        (key,),
    ).fetchone()
    return {"month": key, "inr": float(row[0]), "usd": float(row[1]), "calls": int(row[2])}


@dataclass(frozen=True)
class Decision:
    """The answer to "may this call be made?" — and why, in numbers the owner can check."""

    allowed: bool
    state: str
    actor: str
    spent_inr: float
    projected_inr: float
    ceiling_inr: float
    remaining_inr: float
    reason: str


def decide(
    connection: Any,
    *,
    estimated_inr: float = 0.0,
    actor: str = "automation",
    month: str | None = None,
) -> Decision:
    """Whether a call costing ``estimated_inr`` may be made this month by this actor.

    Automation stops at :data:`AUTOMATION_STOP_INR`; the owner may go on to :data:`BUDGET_INR`.
    The warning band begins at :data:`WARN_INR` for either actor. A call that would reach a
    ceiling is refused, not partly allowed: the call is one indivisible request, and the ceiling
    is a cap that is never touched.
    """
    if actor not in ACTORS:
        raise BudgetError(f"unknown actor {actor!r}; use one of {ACTORS}", kind="bad_actor")
    if estimated_inr < 0:
        raise BudgetError("an estimated cost cannot be negative", kind="bad_amount")
    spend = month_spend(connection, month=month)
    spent = spend["inr"]
    projected = spent + float(estimated_inr)
    ceiling = AUTOMATION_STOP_INR if actor == "automation" else BUDGET_INR
    remaining = max(0.0, ceiling - spent)

    if projected >= ceiling:
        if actor == "automation":
            reason = (
                f"INR {projected:.2f} would reach the automation stop of INR {ceiling:.0f};"
                f" the INR {OWNER_RESERVE_INR:.0f} above it needs an owner-approved action"
            )
        else:
            reason = (
                f"INR {projected:.2f} would reach the monthly budget of INR {ceiling:.0f}"
            )
        return Decision(False, REFUSE, actor, spent, projected, ceiling, remaining, reason)
    if projected >= WARN_INR:
        return Decision(
            True,
            WARN,
            actor,
            spent,
            projected,
            ceiling,
            remaining,
            f"INR {projected:.2f} is in the warning band from INR {WARN_INR:.0f}",
        )
    return Decision(
        True,
        ALLOW,
        actor,
        spent,
        projected,
        ceiling,
        remaining,
        f"INR {projected:.2f} of INR {ceiling:.0f} after this call",
    )


def record_usage(
    connection: Any,
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    fx_inr_per_usd: float,
    cached_tokens: int = 0,
    batch: bool = False,
    workflow: str = "",
    endpoint: str = "",
    parent_id: str = "",
    at: datetime | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Price one real call from the stored table and append it to the ledger.

    ``fx_inr_per_usd`` is the rate the owner was charged at, passed in rather than assumed: a
    hard-coded exchange rate would make every historical rupee figure wrong the day it moved, and
    the ledger is meant to be read months later. A ledger entry is an event, not a natural key, so
    two identical calls are two rows and two charges.
    """
    if fx_inr_per_usd <= 0:
        raise BudgetError("an exchange rate must be positive", kind="bad_fx")
    _check_tokens(input_tokens, output_tokens, cached_tokens)
    moment = at or datetime.now(timezone.utc)
    price = price_for(connection, provider, model, on=moment)
    usd = cost_usd(
        price,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        batch=batch,
    )
    inr = usd * float(fx_inr_per_usd)
    entry = {
        "entry_id": f"led_{uuid.uuid4().hex[:16]}",
        "month": month_key(moment),
        "provider": provider,
        "model": model,
        "endpoint": endpoint,
        "workflow": workflow,
        "parent_id": parent_id,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cached_tokens": int(cached_tokens),
        "usd": usd,
        "fx_rate": float(fx_inr_per_usd),
        "inr": inr,
        "price_id": str(price["price_id"]),
        "created_at": moment.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "detail_json": json.dumps(detail or {}, sort_keys=True),
    }
    connection.execute(
        """
        INSERT INTO budget_ledger (
            entry_id, month, provider, model, endpoint, workflow, parent_id,
            input_tokens, output_tokens, cached_tokens, usd, fx_rate, inr,
            price_id, created_at, detail_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        tuple(entry.values()),
    )
    return entry
