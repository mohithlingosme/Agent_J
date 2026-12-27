"""The SQLite side of the provider registry.

Two tables carry it: ``providers`` (one row per declared route, holding the last
*observed* state) and ``provider_calls`` (the ledger of attempts, each with its
duration and a cost the schema pins at zero). Everything static about a route —
licence, documented allowance, the source of the claim — lives in
:mod:`lexbrief.providers.catalogue` and is joined by id, so a database row can
never drift away from the policy that allows it.

The behaviour that matters is :meth:`ProviderRegistry.require`. An adapter asks it
before working, and one of four things happens:

* ``FREE_AND_AVAILABLE``  → proceed.
* queued or unchecked     → :class:`ProviderDeferred`. The job stays in the queue
  with its prompt and storyboard intact. This is the only permitted response to an
  unavailable free route.
* manual                  → :class:`ProviderManual`. Build the package, name the
  remaining human step.
* unsupported or paid     → :class:`ProviderUnsupported`. Say so; never substitute a
  costlier provider.

There is deliberately no code path here that picks a different provider by price.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Iterable

from lexbrief import policy
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_QUOTA_EXHAUSTED,
    FREE_BUT_QUEUED,
    MANUAL_BROWSER_REQUIRED,
    NOT_EXPOSED,
    STATE_MEANING,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
    CATALOGUE,
    ProviderSpec,
    spec_for,
)
from lexbrief.providers.checks import CheckResult
from lexbrief.sysinfo import utc_now

OK = "ok"
DEFERRED = "deferred"
RATE_LIMITED = "rate_limited"
UNAVAILABLE = "unavailable"
ERROR = "error"
REFUSED = "refused"
MANUAL_DONE = "manual_done"

CALL_STATUSES = (OK, DEFERRED, RATE_LIMITED, UNAVAILABLE, ERROR, REFUSED, MANUAL_DONE)

#: What each real outcome says about the route itself.
STATE_FROM_CALL = {
    OK: FREE_AND_AVAILABLE,
    DEFERRED: FREE_BUT_QUEUED,
    RATE_LIMITED: FREE_QUOTA_EXHAUSTED,
    UNAVAILABLE: TEMPORARILY_UNAVAILABLE,
    ERROR: TEMPORARILY_UNAVAILABLE,
    REFUSED: UNSUPPORTED_OR_PAID,
}


class ProviderUnavailable(RuntimeError):
    """Base: this provider cannot do the work right now."""

    outcome = DEFERRED

    def __init__(self, provider_id: str, state: str, message: str) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.state = state
        self.message = message


class ProviderDeferred(ProviderUnavailable):
    """Free but busy, quota-spent, unreachable or unproven — keep the job queued."""

    outcome = DEFERRED


class ProviderManual(ProviderUnavailable):
    """Only the owner can do this one; the deliverable is a package plus a step."""

    outcome = "manual"


class ProviderUnsupported(ProviderUnavailable):
    """Not available at ₹0, or not offered to us at all."""

    outcome = "failed"


@dataclass(frozen=True)
class CallOutcome:
    """The shape a caller hands back after touching a provider."""

    provider_id: str
    status: str
    seconds: float = 0.0
    detail: str = ""
    item_id: str = ""
    capability: str = ""
    quota_reported: str = NOT_EXPOSED
    cost_inr: float = 0.0

    def __post_init__(self) -> None:
        if self.status not in CALL_STATUSES:
            raise ValueError(
                f"unknown call status {self.status!r}; expected one of {CALL_STATUSES}"
            )


def structural_state(spec: ProviderSpec) -> str:
    """The state a declaration already settles, or ``unchecked`` when only a probe can.

    Manual and unavailable routes need no measurement: the catalogue says what
    they are and policy enforces it. An automatic route says nothing until
    something observes it, which is why it starts out unchecked.
    """
    if spec.automation == "none":
        return UNSUPPORTED_OR_PAID
    if spec.automation == "manual":
        return MANUAL_BROWSER_REQUIRED
    return UNCHECKED


def preview_rows(results: Iterable[CheckResult] = ()) -> list[dict[str, Any]]:
    """The registry as it would read after ``results``, with nothing written anywhere.

    ``scripts\\providers.cmd --dry-run`` uses this so the owner can see the answer
    before the table changes.
    """
    by_id = {str(result.provider_id): result for result in results}
    rows: list[dict[str, Any]] = []
    for spec in CATALOGUE:
        result = by_id.get(spec.provider_id)
        state = result.state if result else structural_state(spec)
        rows.append(
            {
                "provider_id": spec.provider_id,
                "label": spec.label,
                "capability": spec.capability,
                "cost_model": spec.cost_model,
                "state": state,
                "detail": result.detail
                if result
                else (spec.detail if state != UNCHECKED else ""),
                "quota_reported": result.quota_reported if result else NOT_EXPOSED,
                "manual_only": spec.manual_only,
                "setup_hint": (result.setup_hint if result else "") or spec.setup_hint,
                "checked_at": result.checked_at if result else "",
                "updated_at": "",
                "meaning": STATE_MEANING.get(state, ""),
                "declared": True,
                "licence": spec.licence,
                "quota_documented": spec.quota_documented,
                "evidence": spec.evidence,
                "automation": spec.automation,
                "endpoint": spec.endpoint,
                "attempts": 0,
                "last_call": None,
            }
        )
    return rows


class ProviderRegistry:
    """Reads and writes ``providers`` / ``provider_calls`` for one connection."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.conn = connection

    # -- catalogue synchronisation -------------------------------------------

    def sync(self, *, specs: Iterable[ProviderSpec] | None = None) -> dict[str, Any]:
        """Make the table match the declared catalogue, without losing observations.

        A route the owner must drive by hand, or that does not exist for us, is
        already known from the declaration: ``MANUAL_BROWSER_REQUIRED`` and
        ``UNSUPPORTED_OR_PAID`` are structural, not measured, so they are written
        here and never overwritten. Everything else starts at ``unchecked`` — the
        row exists so the panel can show the route and its setup hint, not to imply
        anything was measured. Re-running this never resets a state a probe or a
        real call produced, and — because a state that is never re-stamped has to be
        allowed to age — re-running it over an unchanged row writes nothing at all, so
        ``updated_at`` keeps meaning "the last time anything real happened to this route"
        and ``updated`` counts rows whose *declaration* changed, not rows it touched.
        """
        now = utc_now()
        created = 0
        updated = 0
        for spec in specs or CATALOGUE:
            declared_state = structural_state(spec)
            row = self.conn.execute(
                "SELECT provider_id FROM providers WHERE provider_id = ?",
                (spec.provider_id,),
            ).fetchone()
            if row is None:
                self.conn.execute(
                    """
                    INSERT INTO providers (
                        provider_id, label, capability, cost_model, state, detail,
                        quota_reported, manual_only, setup_hint, checked_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)
                    """,
                    (
                        spec.provider_id,
                        spec.label,
                        spec.capability,
                        spec.cost_model,
                        declared_state,
                        spec.detail[:1000] if declared_state != UNCHECKED else "",
                        NOT_EXPOSED,
                        1 if spec.manual_only else 0,
                        spec.setup_hint,
                        now,
                    ),
                )
                created += 1
            else:
                # A bookkeeping sync is not an observation, and must not look like one.
                # Stamping ``updated_at`` unconditionally re-aged every row to "now" on the
                # first gateway of every process -- once per pass, at its start -- which put
                # ``ModelGateway._refresh_stale_state`` permanently out of reach: a latch
                # measured 12:42Z by the last real attempt read as stamped 14:32Z by a
                # ``sync()`` nobody noticed, and a latch that ages 0 minutes never expires.
                # The write is therefore skipped whole when nothing this function owns has
                # changed.
                existing = self.conn.execute(
                    """
                    SELECT label, capability, cost_model, manual_only, setup_hint,
                           state, detail
                      FROM providers WHERE provider_id = ?
                    """,
                    (spec.provider_id,),
                ).fetchone()
                structural = declared_state != UNCHECKED
                want_state = declared_state if structural else existing["state"]
                want_detail = spec.detail[:1000] if structural else existing["detail"]
                if (
                    str(existing["label"] or "") == str(spec.label)
                    and str(existing["capability"] or "") == str(spec.capability)
                    and str(existing["cost_model"] or "") == str(spec.cost_model)
                    and int(existing["manual_only"] or 0) == (1 if spec.manual_only else 0)
                    and str(existing["setup_hint"] or "") == str(spec.setup_hint)
                    and str(existing["state"] or "") == str(want_state or "")
                    and str(existing["detail"] or "") == str(want_detail or "")
                ):
                    continue
                self.conn.execute(
                    """
                    UPDATE providers
                       SET label = ?, capability = ?, cost_model = ?, manual_only = ?,
                           setup_hint = ?, updated_at = ?,
                           state = CASE WHEN ? != '' THEN ? ELSE state END,
                           detail = CASE WHEN ? != '' THEN ? ELSE detail END
                     WHERE provider_id = ?
                    """,
                    (
                        spec.label,
                        spec.capability,
                        spec.cost_model,
                        1 if spec.manual_only else 0,
                        spec.setup_hint,
                        now,
                        declared_state if declared_state != UNCHECKED else "",
                        declared_state,
                        spec.detail[:1000] if declared_state != UNCHECKED else "",
                        spec.detail[:1000],
                        spec.provider_id,
                    ),
                )
                updated += 1
        declared = {spec.provider_id for spec in (specs or CATALOGUE)}
        stale = [
            str(found["provider_id"])
            for found in self.conn.execute(
                "SELECT provider_id FROM providers"
            ).fetchall()
            if str(found["provider_id"]) not in declared
        ]
        return {"created": created, "updated": updated, "undeclared": stale}

    # -- observations --------------------------------------------------------

    def apply_check(self, result: CheckResult, *, at: str | None = None) -> None:
        """Store what a probe measured. Refuses ids that are not declared."""
        spec = spec_for(result.provider_id)
        if result.state not in STATE_MEANING:
            raise ValueError(f"unknown provider state: {result.state}")
        if spec.manual_only and result.state == FREE_AND_AVAILABLE:
            # A manual route cannot be made automatic by a check.
            raise policy.PolicyViolation(
                f"{spec.provider_id} is declared manual; refusing to store "
                f"{result.state} for it"
            )
        stamp = at or result.checked_at or utc_now()
        self.conn.execute(
            """
            UPDATE providers
               SET state = ?, detail = ?, quota_reported = ?, setup_hint = ?,
                   checked_at = ?, updated_at = ?
             WHERE provider_id = ?
            """,
            (
                result.state,
                result.detail[:1000],
                result.quota_reported or NOT_EXPOSED,
                result.setup_hint or spec.setup_hint,
                stamp,
                stamp,
                spec.provider_id,
            ),
        )

    def apply_checks(self, results: Iterable[CheckResult]) -> int:
        count = 0
        for result in results:
            self.apply_check(result)
            count += 1
        return count

    def record_call(
        self,
        outcome: CallOutcome,
        *,
        at: str | None = None,
        update_state: bool = True,
    ) -> int:
        """Append to the ledger and let a genuine result revise the provider's state.

        The cost is checked here before it is written, and schema v5's
        ``CHECK (cost_inr = 0)`` was the second gate behind this function. v6 widened
        the column to ``>= 0`` for the metered path, so :func:`policy.assert_free`
        below is now the only refusal — which is why it runs first, before any row.
        """
        spec = spec_for(outcome.provider_id)
        metered = spec.capability == "cloud_model" and spec.cost_model == "paid"
        if metered:
            # Only the declared metered cloud route may carry a cost, and never a
            # negative one. Every zero-cost route keeps the strict zero gate.
            if float(outcome.cost_inr) < 0:
                raise policy.PolicyViolation(
                    f"{spec.provider_id}: a cost cannot be negative"
                )
        else:
            policy.assert_free(outcome.cost_inr, provider=spec.provider_id)
        stamp = at or utc_now()
        cost = round(float(outcome.cost_inr), 8) if metered else 0.0
        cursor = self.conn.execute(
            """
            INSERT INTO provider_calls (
                provider_id, capability, item_id, status, requested_at,
                duration_seconds, cost_inr, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                spec.provider_id,
                outcome.capability or spec.capability,
                outcome.item_id,
                outcome.status,
                stamp,
                round(max(0.0, float(outcome.seconds)), 3),
                cost,
                outcome.detail[:800],
            ),
        )
        if update_state:
            state = STATE_FROM_CALL.get(outcome.status)
            if state and not spec.manual_only:
                self.conn.execute(
                    """
                    UPDATE providers
                       SET state = ?, detail = ?, quota_reported = ?, updated_at = ?
                     WHERE provider_id = ?
                    """,
                    (
                        state,
                        f"last real attempt at {stamp}: {outcome.status} — "
                        f"{outcome.detail[:400] or 'no detail'}".strip(),
                        outcome.quota_reported or NOT_EXPOSED,
                        stamp,
                        spec.provider_id,
                    ),
                )
        return int(cursor.lastrowid or 0)

    # -- reading -------------------------------------------------------------

    def rows(self, *, capability: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM providers"
        values: tuple[Any, ...] = ()
        if capability:
            sql += " WHERE capability = ?"
            values = (capability,)
        sql += " ORDER BY capability, provider_id"
        out: list[dict[str, Any]] = []
        for row in self.conn.execute(sql, values).fetchall():
            item = dict(row)
            item["manual_only"] = bool(item.get("manual_only"))
            item["meaning"] = STATE_MEANING.get(str(item.get("state", "")), "")
            try:
                spec = spec_for(str(item["provider_id"]))
            except LookupError:
                item["declared"] = False
                item["licence"] = ""
                item["quota_documented"] = ""
                item["evidence"] = ""
                item["automation"] = "undeclared"
            else:
                item["declared"] = True
                item["licence"] = spec.licence
                item["quota_documented"] = spec.quota_documented
                item["evidence"] = spec.evidence
                item["automation"] = spec.automation
                item["endpoint"] = spec.endpoint
            item["attempts"] = int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM provider_calls WHERE provider_id = ?",
                    (item["provider_id"],),
                ).fetchone()[0]
            )
            last = self.conn.execute(
                """
                SELECT status, requested_at, detail FROM provider_calls
                 WHERE provider_id = ? ORDER BY call_id DESC LIMIT 1
                """,
                (item["provider_id"],),
            ).fetchone()
            item["last_call"] = dict(last) if last is not None else None
            out.append(item)
        return out

    def row(self, provider_id: str) -> dict[str, Any] | None:
        for item in self.rows():
            if item["provider_id"] == str(provider_id):
                return item
        return None

    def state_of(self, provider_id: str) -> str:
        row = self.row(provider_id)
        return str(row["state"]) if row else UNCHECKED

    def calls(self, provider_id: str = "", *, limit: int = 20) -> list[dict[str, Any]]:
        if provider_id:
            rows = self.conn.execute(
                """
                SELECT * FROM provider_calls WHERE provider_id = ?
                 ORDER BY call_id DESC LIMIT ?
                """,
                (provider_id, max(1, int(limit))),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM provider_calls ORDER BY call_id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def totals(self) -> dict[str, int]:
        """Call counts by status — the only usage numbers this platform shows."""
        return {
            str(row["status"]): int(row["n"])
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM provider_calls GROUP BY status"
            ).fetchall()
        }

    # -- the gate ------------------------------------------------------------

    def require(self, provider_id: str, *, allow_queued: bool = False) -> dict[str, Any]:
        """Return the row when the provider may work now, else raise by category."""
        row = self.row(provider_id)
        if row is None:
            raise ProviderUnsupported(
                provider_id,
                UNCHECKED,
                f"{provider_id} is not in the provider table; run "
                r"scripts\providers.cmd first",
            )
        state = str(row["state"])
        if state == FREE_AND_AVAILABLE:
            return row
        hint = str(row.get("setup_hint") or "").strip()
        detail = str(row.get("detail") or "").strip()
        if state == MANUAL_BROWSER_REQUIRED:
            raise ProviderManual(
                provider_id,
                state,
                f"{provider_id} needs the owner in a browser. {detail} {hint}".strip(),
            )
        if state == UNSUPPORTED_OR_PAID:
            raise ProviderUnsupported(
                provider_id,
                state,
                f"{provider_id} is not available at ₹0. {detail}".strip(),
            )
        if state == UNCHECKED and not allow_queued:
            raise ProviderDeferred(
                provider_id,
                state,
                f"{provider_id} has not been observed yet, so it cannot be claimed "
                f"to work. {detail or 'Run the provider check.'}".strip(),
            )
        raise ProviderDeferred(
            provider_id,
            state,
            f"{provider_id} is {state}: {detail or 'no detail'}. The job stays queued "
            "instead of falling back to anything that costs money.".strip(),
        )

    # -- display -------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for row in self.rows():
            counts[str(row["state"])] = counts.get(str(row["state"]), 0) + 1
        try:
            from lexbrief import budget

            cost = float(budget.month_spend(self.conn)["inr"])
        except Exception:
            cost = 0.0
        return {
            "providers": sum(counts.values()),
            "by_state": counts,
            "calls": self.totals(),
            "cost_inr": cost,
            "budget_inr": policy.BUDGET_INR,
        }

    def panel_view(self) -> list[dict[str, Any]]:
        """Rows grouped for the dashboard, with the honest wording pre-computed.

        Kept separate from :meth:`rows` so the template never has to decide how to
        phrase an unknown: a provider nobody has probed reads as "not checked", and
        a quota no provider has reported reads as :data:`NOT_EXPOSED`.
        """
        order = {
            "model": 0,
            "image": 1,
            "video": 2,
            "tts": 3,
            "asr": 4,
            "publish": 5,
            "analytics": 6,
            "news": 7,
            "manual": 8,
        }
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in self.rows():
            groups.setdefault(str(row["capability"]), []).append(row)
        views: list[dict[str, Any]] = []
        for capability in sorted(groups, key=lambda name: order.get(name, 99)):
            views.append(
                {
                    "capability": capability,
                    "providers": [
                        {
                            "provider_id": row["provider_id"],
                            "label": row["label"],
                            "state": row["state"],
                            "state_label": "not checked"
                            if row["state"] == UNCHECKED
                            else row["state"].replace("_", " ").title(),
                            "meaning": row["meaning"],
                            "detail": row["detail"] or (
                                spec_for(row["provider_id"]).detail
                                if row["declared"]
                                else ""
                            ),
                            "setup_hint": row["setup_hint"],
                            "manual_only": row["manual_only"],
                            "cost_model": row["cost_model"],
                            "automation": row["automation"],
                            "licence": row["licence"],
                            "quota": {
                                "documented": row["quota_documented"] or NOT_EXPOSED,
                                "reported": row["quota_reported"] or NOT_EXPOSED,
                            },
                            "checked_at": row["checked_at"],
                            "attempts": row["attempts"],
                            "last_call": row["last_call"],
                            "usable": row["state"] == FREE_AND_AVAILABLE,
                            "deferred": row["state"] in (
                                FREE_BUT_QUEUED,
                                FREE_QUOTA_EXHAUSTED,
                                TEMPORARILY_UNAVAILABLE,
                                UNCHECKED,
                            ),
                        }
                        for row in groups[capability]
                    ],
                }
            )
        return views


def unusable(exc: BaseException) -> str:
    """Map a provider error onto the queue outcome the brief demands.

    ``deferred`` keeps the job and its storyboard for a later retry, ``manual``
    means a ready-to-post package was produced instead, and ``failed`` is reserved
    for a route that cannot exist at ₹0. Nothing here returns a paid fallback.
    """
    if isinstance(exc, ProviderManual):
        return "manual"
    if isinstance(exc, ProviderUnsupported):
        return "failed"
    if isinstance(exc, ProviderDeferred):
        return "deferred"
    if isinstance(exc, policy.PolicyViolation):
        return "failed"
    return "deferred"
