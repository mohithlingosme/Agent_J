"""Goals and KPI management for MohithBrief Studio (Phase 7, MB7-01 / MB7-02).

What this module refuses to do
------------------------------
* **It never invents a number.** Creating a goal stores only what the owner wrote:
  a missing baseline or target stays ``NULL``, and a goal with no measurement has
  ``current_value = NULL`` — *missing is not zero*. :func:`derive_status` returns
  ``unset`` and ``progress_pct = None`` in that case rather than reporting ``0%``.
* **A goal without a measurement source is rejected.** The source says where the
  number will come from ("YouTube Studio weekly export", "analytics:impressions:youtube"
  or "manual: owner count on the first of each month"). A target nobody can measure
  is a wish, and the guide (§4.10) asks for a measurement source on every goal.
* **No seeded subscriber or follower targets.** Nothing in this module creates goals
  on its own. :func:`seed_demo_goal` exists only when a caller passes ``is_demo=True``
  explicitly and the row is then labelled as demo everywhere.
* **Measurements carry their provenance.** Every row in ``goal_measurements`` records
  the method (``api``, ``manual`` or ``imported``), the formula when one was used, the
  measurement period and the retrieval timestamp. A derived metric (a rate, ratio,
  average or retention figure) must state its formula.
* **History is append-only.** Every create, update, measurement and delete is logged
  both in the goal's own ``detail_json["history"]`` and in the hash-chained audit log
  (``goals.goal.created``, ``goals.goal.updated``, ``goals.measurement.recorded``,
  ``goals.goal.deleted``).

Status rules
------------
``status`` is derived from the goal and its latest measurement, never set by hand:

1. ``unset`` — no target yet, or no measurement recorded yet (missing metric).
2. ``achieved`` — the current value has reached the target (``>=`` when the goal is
   higher-is-better, ``<=`` when it is lower-is-better; direction is downward when a
   baseline exists and the target is below it, otherwise upward).
3. ``missed`` — the deadline date has passed (UTC) without reaching the target.
4. ``in_progress`` — not reached, not passed, and no baseline or deadline to pace against.
5. Otherwise the goal is paced: ``actual`` progress is ``(current - baseline) /
   (target - baseline)``; ``expected`` is the share of the time from the goal's
   creation to its deadline that has elapsed. ``on_track`` when ``actual`` is within
   :data:`ON_TRACK_SLACK` of ``expected``, else ``at_risk``.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Mapping

from lexbrief.analytics import store as analytics_store
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now
from lexbrief.studio import audit

__all__ = [
    "GOAL_TYPES",
    "GOAL_TYPE_LABELS",
    "GOAL_TYPE_MEANINGS",
    "SCOPES",
    "STATUSES",
    "STATUS_LABELS",
    "METHODS",
    "SOURCE_STATUSES",
    "SOURCE_STATUS_LABELS",
    "ON_TRACK_SLACK",
    "GoalError",
    "derive_status",
    "create_goal",
    "get_goal",
    "list_goals",
    "update_goal",
    "delete_goal",
    "record_measurement",
    "list_measurements",
    "record_from_analytics",
    "goal_summary",
]

GOAL_TYPES: tuple[str, ...] = ("outcome", "operational")

GOAL_TYPE_LABELS: dict[str, str] = {
    "outcome": "Outcome goal",
    "operational": "Operational goal",
}

GOAL_TYPE_MEANINGS: dict[str, str] = {
    "outcome": (
        "audience growth, relevant reach, website readership, newsletter growth, "
        "credibility or business opportunities"
    ),
    "operational": (
        "research dossiers completed, campaigns approved, videos rendered, assets "
        "published, factual corrections, production cost or delivery reliability"
    ),
}

#: Suggested scopes. Any lowercase slug is accepted so an owner can add their own.
SCOPES: tuple[str, ...] = (
    "brand",
    "platform",
    "pillar",
    "format",
    "website",
    "newsletter",
    "youtube",
    "linkedin",
    "instagram",
    "facebook",
    "x",
    "threads",
    "budget",
    "production",
)

STATUSES: tuple[str, ...] = ("unset", "in_progress", "on_track", "at_risk", "achieved", "missed")

STATUS_LABELS: dict[str, str] = {
    "unset": "Unset — awaiting a target or first measurement",
    "in_progress": "In progress — no pace to judge against yet",
    "on_track": "On track",
    "at_risk": "At risk",
    "achieved": "Achieved",
    "missed": "Missed",
}

#: How the value was obtained. Mirrors :data:`lexbrief.analytics.store.SOURCES`.
METHODS: tuple[str, ...] = ("api", "manual", "imported")

SOURCE_STATUSES: tuple[str, ...] = ("unset",) + METHODS

SOURCE_STATUS_LABELS: dict[str, str] = {
    "unset": "Unset — no measurement recorded",
    "api": "API — a platform answered with this number",
    "manual": "Manual — a person recorded this number",
    "imported": "Imported — read from an exported file",
}

#: How far below the elapsed share of time an actual progress may fall before a goal is at risk.
ON_TRACK_SLACK = 0.10

_MAX_TITLE = 200
_MAX_TEXT = 4000
_MAX_SHORT = 160
_MAX_NOTE = 1000
_SLUG_RE = re.compile(r"^[a-z][a-z0-9_:.-]{0,39}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DERIVED_METRIC_RE = re.compile(r"(rate|ratio|ctr|average|retention|percent|pct)", re.I)


class GoalError(ValueError):
    """A goal or measurement action that cannot be carried out as asked. Carries a stable code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "validation",
        errors: list[dict[str, Any]] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.errors = list(errors or [])


# -- small validation helpers ------------------------------------------------


def _text(value: object, limit: int = _MAX_SHORT) -> str:
    return str(value or "").strip()[:limit]


def _field_error(field: str, message: str, *, code: str = "validation") -> GoalError:
    return GoalError(message, code=code, errors=[{"field": field, "message": message}])


def _number(value: object, field: str) -> float | None:
    """A finite float, or ``None`` when the caller left the field empty (never zero)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise _field_error(field, f"{field} must be a number, not a boolean")
    if isinstance(value, str) and not value.strip():
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise _field_error(field, f"{field} must be a number") from None
    if not math.isfinite(number):
        raise _field_error(field, f"{field} must be a finite number")
    return number


def _check_slug(value: object, field: str, *, required: bool = False) -> str:
    text = _text(value, 40).lower()
    if not text:
        if required:
            raise _field_error(field, f"{field} is required")
        return ""
    if not _SLUG_RE.match(text):
        raise _field_error(
            field,
            f"{field} must start with a lowercase letter and use only lowercase letters, "
            "digits, hyphens, underscores, dots or colons (at most 40 characters)",
        )
    return text


def _check_date(value: object, field: str) -> str:
    text = _text(value, 10)
    if not text:
        return ""
    if not _DATE_RE.match(text):
        raise _field_error(field, f"{field} must be an ISO date such as 2027-03-31")
    try:
        date.fromisoformat(text)
    except ValueError:
        raise _field_error(field, f"{field} is not a real calendar date") from None
    return text


def _check_period(period_start: object, period_end: object) -> tuple[str, str]:
    start = _check_date(period_start, "period_start")
    end = _check_date(period_end, "period_end")
    if bool(start) != bool(end):
        raise _field_error(
            "period",
            "a measurement period needs both period_start and period_end, or neither",
        )
    if start and end and start > end:
        raise _field_error("period", "period_start must not be after period_end")
    return start, end


def parse_moment(value: object) -> datetime | None:
    """An aware UTC datetime from an ISO string / datetime, or ``None`` when unparseable."""
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value or "").strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _moment_or_raise(value: object, field: str) -> tuple[str, datetime]:
    moment = parse_moment(value)
    if moment is None:
        raise _field_error(field, f"{field} must be an ISO timestamp such as 2026-12-16T09:00:00+00:00")
    return moment.isoformat(timespec="seconds"), moment


def _now_moment(now: datetime | str | None) -> datetime:
    if now is None:
        moment = parse_moment(utc_now())
        return moment or datetime.now(timezone.utc)
    parsed = parse_moment(now)
    if parsed is None:
        raise _field_error("now", "now must be an ISO timestamp")
    return parsed


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(text: object, fallback: Any) -> Any:
    try:
        data = json.loads(str(text or ""))
    except ValueError:
        return fallback
    return data if data is not None else fallback


def _detail_of(row: Mapping[str, Any]) -> dict[str, Any]:
    detail = _loads(row.get("detail_json"), {})
    return detail if isinstance(detail, dict) else {}


def _history_of(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    history = _detail_of(row).get("history")
    return list(history) if isinstance(history, list) else []


# -- status derivation -------------------------------------------------------


def derive_status(goal: Mapping[str, Any], *, now: datetime | str | None = None) -> dict[str, Any]:
    """The goal's status, progress and pace, computed from its own numbers.

    Missing values stay missing: with no target or no measurement, ``status`` is
    ``unset`` and ``progress_pct`` is ``None`` — never ``0``.
    """
    target = goal.get("target_value")
    current = goal.get("current_value")
    baseline = goal.get("baseline_value")
    deadline = _text(goal.get("deadline"), 10)

    result: dict[str, Any] = {
        "status": "unset",
        "status_label": STATUS_LABELS["unset"],
        "progress_pct": None,
        "expected_pct": None,
        "reason": "",
    }
    if target is None:
        result["reason"] = "no target value has been set"
        return result
    if current is None:
        result["reason"] = "no measurement has been recorded; the value is missing, not zero"
        return result

    target_f = float(target)
    current_f = float(current)
    baseline_f = float(baseline) if baseline is not None else None

    downward = baseline_f is not None and target_f < baseline_f
    if baseline_f is None:
        downward = target_f < 0
    reached = current_f <= target_f if downward else current_f >= target_f

    progress: float | None = None
    if baseline_f is not None and target_f != baseline_f:
        progress = round((current_f - baseline_f) / (target_f - baseline_f) * 100.0, 2)

    if reached:
        result.update(
            status="achieved",
            status_label=STATUS_LABELS["achieved"],
            progress_pct=progress,
            reason="the current value has reached the target",
        )
        return result

    now_dt = _now_moment(now)
    deadline_dt: datetime | None = None
    if deadline:
        try:
            parsed_day = date.fromisoformat(deadline)
        except ValueError:
            parsed_day = None
        if parsed_day is not None:
            deadline_dt = datetime(
                parsed_day.year, parsed_day.month, parsed_day.day, 23, 59, 59, tzinfo=timezone.utc
            )
            if now_dt > deadline_dt:
                result.update(
                    status="missed",
                    status_label=STATUS_LABELS["missed"],
                    progress_pct=progress,
                    reason=f"the deadline {deadline} has passed without reaching the target",
                )
                return result

    if progress is None or deadline_dt is None:
        result.update(
            status="in_progress",
            status_label=STATUS_LABELS["in_progress"],
            progress_pct=progress,
            reason=(
                "no baseline to compute progress from"
                if progress is None
                else "no deadline to pace against"
            ),
        )
        return result

    created = parse_moment(goal.get("created_at")) or now_dt
    total = (deadline_dt - created).total_seconds()
    elapsed = 1.0 if total <= 0 else (now_dt - created).total_seconds() / total
    elapsed = max(0.0, min(1.0, elapsed))
    expected_pct = round(elapsed * 100.0, 2)
    actual = progress / 100.0
    if actual >= elapsed - ON_TRACK_SLACK:
        status = "on_track"
        reason = (
            f"progress {progress:g}% is at or within {int(ON_TRACK_SLACK * 100)} points of the "
            f"{expected_pct:g}% elapsed share of the time to the deadline"
        )
    else:
        status = "at_risk"
        reason = (
            f"progress {progress:g}% is more than {int(ON_TRACK_SLACK * 100)} points behind the "
            f"{expected_pct:g}% elapsed share of the time to the deadline"
        )
    result.update(
        status=status,
        status_label=STATUS_LABELS[status],
        progress_pct=progress,
        expected_pct=expected_pct,
        reason=reason,
    )
    return result


# -- row access --------------------------------------------------------------


def _row(conn: sqlite3.Connection, goal_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (str(goal_id or ""),)).fetchone()
    return dict(row) if row is not None else None


def _require(conn: sqlite3.Connection, goal_id: str) -> dict[str, Any]:
    row = _row(conn, goal_id)
    if row is None:
        raise GoalError(f"no goal {goal_id}", code="not_found")
    return row


def _measurement_dict(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "measurement_id": str(row.get("measurement_id") or ""),
        "goal_id": str(row.get("goal_id") or ""),
        "value": float(row["value"]) if row.get("value") is not None else None,
        "method": str(row.get("method") or "manual"),
        "period_start": str(row.get("period_start") or ""),
        "period_end": str(row.get("period_end") or ""),
        "formula": str(row.get("formula") or ""),
        "source_ref": str(row.get("source_ref") or ""),
        "retrieved_at": str(row.get("retrieved_at") or ""),
        "notes": str(row.get("notes") or ""),
        "created_at": str(row.get("created_at") or ""),
    }


def _hydrate(
    row: Mapping[str, Any],
    *,
    measurements: list[dict[str, Any]] | None = None,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    goal = {
        "goal_id": str(row.get("goal_id") or ""),
        "profile_id": str(row.get("profile_id") or "") or None,
        "title": str(row.get("title") or ""),
        "description": str(row.get("description") or ""),
        "goal_type": str(row.get("goal_type") or "operational"),
        "goal_type_label": GOAL_TYPE_LABELS.get(
            str(row.get("goal_type") or "operational"), "Operational goal"
        ),
        "goal_type_meaning": GOAL_TYPE_MEANINGS.get(str(row.get("goal_type") or "operational"), ""),
        "scope": str(row.get("scope") or "brand"),
        "owner": str(row.get("owner") or "owner"),
        "metric": str(row.get("metric") or ""),
        "unit": str(row.get("unit") or ""),
        "baseline_value": float(row["baseline_value"]) if row.get("baseline_value") is not None else None,
        "target_value": float(row["target_value"]) if row.get("target_value") is not None else None,
        "deadline": str(row.get("deadline") or ""),
        "measurement_source": str(row.get("measurement_source") or ""),
        "source_status": str(row.get("source_status") or "unset"),
        "source_status_label": SOURCE_STATUS_LABELS.get(
            str(row.get("source_status") or "unset"), SOURCE_STATUS_LABELS["unset"]
        ),
        "current_value": float(row["current_value"]) if row.get("current_value") is not None else None,
        "is_demo": bool(row.get("is_demo")),
        "detail": _detail_of(row),
        "history": _history_of(row),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
    }
    derived = derive_status(goal, now=now)
    goal["status"] = derived["status"]
    goal["status_label"] = derived["status_label"]
    goal["progress_pct"] = derived["progress_pct"]
    goal["expected_pct"] = derived["expected_pct"]
    goal["status_reason"] = derived["reason"]
    if measurements is not None:
        goal["measurements"] = measurements
    return goal


# -- goals CRUD --------------------------------------------------------------


def _clean_fields(
    *,
    title: object | None = None,
    description: object | None = None,
    goal_type: object | None = None,
    scope: object | None = None,
    owner: object | None = None,
    metric: object | None = None,
    unit: object | None = None,
    baseline_value: object | None = None,
    target_value: object | None = None,
    deadline: object | None = None,
    measurement_source: object | None = None,
    profile_id: object | None = None,
) -> dict[str, Any]:
    title_text = _text(title, _MAX_TITLE)
    if not title_text:
        raise _field_error("title", "a goal needs a title")
    type_text = _text(goal_type or "operational", 20).lower()
    if type_text not in GOAL_TYPES:
        raise _field_error(
            "goal_type", "goal_type must be 'outcome' or 'operational' (" + ", ".join(GOAL_TYPES) + ")"
        )
    scope_text = _check_slug(scope or "brand", "scope")
    owner_text = _text(owner or "owner", 80) or "owner"
    metric_text = _text(metric, 80).lower()
    if not metric_text:
        raise _field_error("metric", "a goal needs a metric, for example website_sessions or dossiers_completed")
    unit_text = _text(unit, 40)
    baseline = _number(baseline_value, "baseline_value")
    target = _number(target_value, "target_value")
    deadline_text = _check_date(deadline, "deadline")
    source_text = _text(measurement_source, 300)
    if not source_text:
        raise _field_error(
            "measurement_source",
            "a goal needs a measurement source: name where the value will come from "
            "(a platform export, an analytics query or a manual count)",
        )
    return {
        "title": title_text,
        "description": _text(description, _MAX_TEXT),
        "goal_type": type_text,
        "scope": scope_text,
        "owner": owner_text,
        "metric": metric_text,
        "unit": unit_text,
        "baseline_value": baseline,
        "target_value": target,
        "deadline": deadline_text,
        "measurement_source": source_text,
        "profile_id": _text(profile_id, 80) or None,
    }


def create_goal(
    conn: sqlite3.Connection,
    *,
    title: object,
    measurement_source: object,
    goal_type: object = "operational",
    scope: object = "brand",
    owner: object = "owner",
    description: object = "",
    metric: object = "",
    unit: object = "",
    baseline_value: object = None,
    target_value: object = None,
    deadline: object = "",
    profile_id: object = None,
    is_demo: object = False,
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Create one goal, unset until measured. Never fills in a number the owner did not give."""
    fields = _clean_fields(
        title=title,
        description=description,
        goal_type=goal_type,
        scope=scope,
        owner=owner,
        metric=metric,
        unit=unit,
        baseline_value=baseline_value,
        target_value=target_value,
        deadline=deadline,
        measurement_source=measurement_source,
        profile_id=profile_id,
    )
    if fields["deadline"] and fields["deadline"] < _now_moment(now).date().isoformat():
        raise _field_error("deadline", "a new goal's deadline must not be in the past")
    stamp = _now_moment(now).isoformat(timespec="seconds")
    actor_text = _text(actor, 60) or "owner"
    demo = 1 if (is_demo is True or str(is_demo).strip().lower() in ("1", "true", "yes", "on")) else 0
    detail = {
        "history": [
            {
                "at": stamp,
                "actor": actor_text,
                "action": "created",
                "changes": {
                    key: fields[key]
                    for key in (
                        "title",
                        "goal_type",
                        "scope",
                        "owner",
                        "metric",
                        "baseline_value",
                        "target_value",
                        "deadline",
                        "measurement_source",
                    )
                },
                "is_demo": bool(demo),
            }
        ]
    }
    if demo:
        detail["demo_note"] = "Demo-labelled goal: editable and not an agreed objective."
    base_id = deterministic_id("goal", fields["title"], stamp, actor_text)
    goal_id = base_id
    suffix = 1
    while conn.execute("SELECT 1 FROM goals WHERE goal_id = ?", (goal_id,)).fetchone() is not None:
        suffix += 1
        goal_id = deterministic_id("goal", fields["title"], stamp, actor_text, str(suffix))
    conn.execute(
        """
        INSERT INTO goals (
            goal_id, profile_id, title, description, goal_type, scope, owner, metric, unit,
            baseline_value, target_value, deadline, measurement_source, source_status,
            current_value, status, is_demo, detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unset', NULL, 'unset', ?, ?, ?, ?)
        """,
        (
            goal_id,
            fields["profile_id"],
            fields["title"],
            fields["description"],
            fields["goal_type"],
            fields["scope"],
            fields["owner"],
            fields["metric"],
            fields["unit"],
            fields["baseline_value"],
            fields["target_value"],
            fields["deadline"],
            fields["measurement_source"],
            demo,
            _dumps(detail),
            stamp,
            stamp,
        ),
    )
    audit.record(
        conn,
        "goals.goal.created",
        actor=actor_text,
        entity_type="goal",
        entity_id=goal_id,
        detail={
            "title": fields["title"],
            "goal_type": fields["goal_type"],
            "metric": fields["metric"],
            "measurement_source": fields["measurement_source"],
            "is_demo": bool(demo),
        },
    )
    conn.commit()
    return get_goal(conn, goal_id, now=now)


_UNSET = object()


def update_goal(
    conn: sqlite3.Connection,
    goal_id: str,
    *,
    title: Any = _UNSET,
    description: Any = _UNSET,
    goal_type: Any = _UNSET,
    scope: Any = _UNSET,
    owner: Any = _UNSET,
    metric: Any = _UNSET,
    unit: Any = _UNSET,
    baseline_value: Any = _UNSET,
    target_value: Any = _UNSET,
    deadline: Any = _UNSET,
    measurement_source: Any = _UNSET,
    profile_id: Any = _UNSET,
    is_demo: Any = _UNSET,
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Change named fields of a goal, re-validate, append history and re-derive status."""
    row = _require(conn, goal_id)
    current_fields = {
        "title": row["title"],
        "description": row["description"],
        "goal_type": row["goal_type"],
        "scope": row["scope"],
        "owner": row["owner"],
        "metric": row["metric"],
        "unit": row["unit"],
        "baseline_value": row["baseline_value"],
        "target_value": row["target_value"],
        "deadline": row["deadline"],
        "measurement_source": row["measurement_source"],
        "profile_id": row["profile_id"],
    }
    supplied = {
        "title": title,
        "description": description,
        "goal_type": goal_type,
        "scope": scope,
        "owner": owner,
        "metric": metric,
        "unit": unit,
        "baseline_value": baseline_value,
        "target_value": target_value,
        "deadline": deadline,
        "measurement_source": measurement_source,
        "profile_id": profile_id,
    }
    changed_names = [name for name, value in supplied.items() if value is not _UNSET]
    if not changed_names and is_demo is _UNSET:
        raise GoalError("no goal fields were supplied to update", code="validation")
    merged = dict(current_fields)
    for name in changed_names:
        merged[name] = supplied[name]
    fields = _clean_fields(**merged)

    changes: dict[str, dict[str, Any]] = {}
    for name, new_value in fields.items():
        old_value = current_fields[name]
        if name == "deadline" and new_value and new_value != old_value:
            if new_value < datetime.now(timezone.utc).date().isoformat():
                raise _field_error("deadline", "a goal's new deadline must not be in the past")
        if old_value != new_value:
            changes[name] = {"from": old_value, "to": new_value}
    demo_flag = bool(row["is_demo"]) if is_demo is _UNSET else bool(is_demo)
    if is_demo is not _UNSET and bool(row["is_demo"]) != demo_flag:
        changes["is_demo"] = {"from": bool(row["is_demo"]), "to": demo_flag}
    if not changes:
        raise GoalError("the update did not change any goal field", code="validation")

    stamp = _now_moment(now).isoformat(timespec="seconds")
    actor_text = _text(actor, 60) or "owner"
    detail = _detail_of(row)
    history = detail.get("history") if isinstance(detail.get("history"), list) else []
    history = list(history) + [
        {"at": stamp, "actor": actor_text, "action": "updated", "changes": changes}
    ]
    detail["history"] = history

    candidate = dict(row)
    candidate.update(fields)
    derived = derive_status(candidate, now=now)
    conn.execute(
        """
        UPDATE goals SET
            profile_id = ?, title = ?, description = ?, goal_type = ?, scope = ?, owner = ?,
            metric = ?, unit = ?, baseline_value = ?, target_value = ?, deadline = ?,
            measurement_source = ?, current_value = ?, status = ?, is_demo = ?,
            detail_json = ?, updated_at = ?
         WHERE goal_id = ?
        """,
        (
            fields["profile_id"],
            fields["title"],
            fields["description"],
            fields["goal_type"],
            fields["scope"],
            fields["owner"],
            fields["metric"],
            fields["unit"],
            fields["baseline_value"],
            fields["target_value"],
            fields["deadline"],
            fields["measurement_source"],
            row["current_value"],
            derived["status"],
            1 if demo_flag else 0,
            _dumps(detail),
            stamp,
            goal_id,
        ),
    )
    audit.record(
        conn,
        "goals.goal.updated",
        actor=actor_text,
        entity_type="goal",
        entity_id=goal_id,
        detail={"changed": sorted(changes), "status": derived["status"]},
    )
    conn.commit()
    return get_goal(conn, goal_id, now=now)


def delete_goal(conn: sqlite3.Connection, goal_id: str, *, actor: str = "owner") -> dict[str, Any]:
    """Delete a goal and its measurements (cascade). Audit records the fact and the count."""
    row = _require(conn, goal_id)
    count = int(
        conn.execute(
            "SELECT COUNT(*) FROM goal_measurements WHERE goal_id = ?", (goal_id,)
        ).fetchone()[0]
        or 0
    )
    conn.execute("DELETE FROM goals WHERE goal_id = ?", (goal_id,))
    audit.record(
        conn,
        "goals.goal.deleted",
        actor=_text(actor, 60) or "owner",
        entity_type="goal",
        entity_id=goal_id,
        detail={"title": row["title"], "measurements_deleted": count},
    )
    conn.commit()
    return {"deleted": True, "goal_id": goal_id, "measurements_deleted": count}


def list_measurements(
    conn: sqlite3.Connection, goal_id: str, *, limit: int = 200
) -> list[dict[str, Any]]:
    _require(conn, goal_id)
    capped = max(1, min(int(limit or 200), 1000))
    rows = conn.execute(
        "SELECT * FROM goal_measurements WHERE goal_id = ?"
        " ORDER BY retrieved_at DESC, created_at DESC, measurement_id DESC LIMIT ?",
        (goal_id, capped),
    ).fetchall()
    return [_measurement_dict(dict(row)) for row in rows]


def get_goal(
    conn: sqlite3.Connection,
    goal_id: str,
    *,
    include_measurements: bool = True,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """One goal with its measurement history and its derived status. Missing stays ``None``."""
    row = _require(conn, goal_id)
    measurements = list_measurements(conn, goal_id) if include_measurements else None
    goal = _hydrate(row, measurements=measurements, now=now)
    goal["measurement_count"] = len(measurements) if measurements is not None else int(
        conn.execute(
            "SELECT COUNT(*) FROM goal_measurements WHERE goal_id = ?", (goal_id,)
        ).fetchone()[0]
        or 0
    )
    return goal


def list_goals(
    conn: sqlite3.Connection,
    *,
    goal_type: str = "",
    status: str = "",
    include_demo: bool = True,
    limit: int = 200,
    now: datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Goals newest deadline first. ``status`` filters on the derived status, computed live."""
    type_filter = _text(goal_type, 20).lower()
    if type_filter and type_filter not in GOAL_TYPES:
        raise _field_error("goal_type", "goal_type must be 'outcome' or 'operational'")
    status_filter = _text(status, 20).lower()
    if status_filter and status_filter not in STATUSES:
        raise _field_error("status", "unknown status; expected one of " + ", ".join(STATUSES))
    capped = max(1, min(int(limit or 200), 1000))
    clauses: list[str] = []
    params: list[Any] = []
    if type_filter:
        clauses.append("goal_type = ?")
        params.append(type_filter)
    if not include_demo:
        clauses.append("is_demo = 0")
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        "SELECT g.*, (SELECT COUNT(*) FROM goal_measurements m WHERE m.goal_id = g.goal_id)"
        " AS measurement_count FROM goals g"
        f"{where}"
        " ORDER BY CASE WHEN g.deadline = '' THEN 1 ELSE 0 END, g.deadline, g.created_at DESC"
        " LIMIT ?",
        tuple(params) + (capped,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for raw in rows:
        row = dict(raw)
        goal = _hydrate(row, now=now)
        goal["measurement_count"] = int(row.get("measurement_count") or 0)
        if status_filter and goal["status"] != status_filter:
            continue
        out.append(goal)
    return out


def goal_summary(conn: sqlite3.Connection, *, now: datetime | str | None = None) -> dict[str, Any]:
    """Counts for the Goals page header, computed from the live rows."""
    goals = list_goals(conn, include_demo=True, limit=1000, now=now)
    by_type = {name: 0 for name in GOAL_TYPES}
    by_status = {name: 0 for name in STATUSES}
    for goal in goals:
        by_type[goal["goal_type"]] = by_type.get(goal["goal_type"], 0) + 1
        by_status[goal["status"]] = by_status.get(goal["status"], 0) + 1
    return {
        "total": len(goals),
        "by_type": by_type,
        "by_status": by_status,
        "demo": sum(1 for goal in goals if goal["is_demo"]),
        "measured": sum(1 for goal in goals if goal["current_value"] is not None),
        "unmeasured": sum(1 for goal in goals if goal["current_value"] is None),
    }


# -- measurements ------------------------------------------------------------


def record_measurement(
    conn: sqlite3.Connection,
    goal_id: str,
    *,
    value: object,
    method: str = "manual",
    period_start: object = "",
    period_end: object = "",
    formula: object = "",
    source_ref: object = "",
    retrieved_at: object = "",
    notes: object = "",
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Store one measured value with its provenance and update the goal's current value.

    ``value`` must be a finite number. A caller with a missing metric passes nothing and
    records nothing — missing is never converted to zero. Zero is accepted only when it
    is the measured value itself.
    """
    goal = _require(conn, goal_id)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise _field_error(
            "value",
            "a measurement needs a number; a missing metric stays missing and is never recorded as zero",
        )
    if isinstance(value, bool):
        raise _field_error("value", "value must be a number, not a boolean")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise _field_error("value", "value must be a number") from None
    if not math.isfinite(number):
        raise _field_error("value", "value must be a finite number")

    method_text = _text(method or "manual", 20).lower()
    if method_text not in METHODS:
        raise _field_error(
            "method", "method must be one of " + ", ".join(METHODS)
        )
    start, end = _check_period(period_start, period_end)
    formula_text = _text(formula, 500)
    metric_name = str(goal.get("metric") or "")
    if not formula_text and _DERIVED_METRIC_RE.search(metric_name):
        raise _field_error(
            "formula",
            f"metric {metric_name!r} is a derived figure; record the formula that produced it "
            "(for example '(likes + comments + shares + saves) / reach')",
        )
    source_ref_text = _text(source_ref, 500)
    notes_text = _text(notes, _MAX_NOTE)
    stamp = _now_moment(now).isoformat(timespec="seconds")
    if retrieved_at is None or not str(retrieved_at).strip():
        retrieved_text, retrieved_moment = stamp, parse_moment(stamp)
        assert retrieved_moment is not None
    else:
        retrieved_text, retrieved_moment = _moment_or_raise(retrieved_at, "retrieved_at")
    actor_text = _text(actor, 60) or "owner"

    measurement_id = deterministic_id(
        "gms", goal_id, retrieved_text, method_text, repr(number), start, end
    )
    if conn.execute(
        "SELECT 1 FROM goal_measurements WHERE measurement_id = ?", (measurement_id,)
    ).fetchone() is not None:
        raise GoalError(
            "an identical measurement (same goal, retrieval time, method, value and period) "
            "was already recorded",
            code="conflict",
        )

    conn.execute(
        """
        INSERT INTO goal_measurements (
            measurement_id, goal_id, value, method, period_start, period_end, formula,
            source_ref, retrieved_at, notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            measurement_id,
            goal_id,
            number,
            method_text,
            start,
            end,
            formula_text,
            source_ref_text,
            retrieved_text,
            notes_text,
            stamp,
        ),
    )

    latest_row = conn.execute(
        "SELECT retrieved_at FROM goal_measurements WHERE goal_id = ?"
        " ORDER BY retrieved_at DESC, created_at DESC, measurement_id DESC LIMIT 1",
        (goal_id,),
    ).fetchone()
    latest_moment = parse_moment(latest_row[0]) if latest_row is not None else None
    applied = latest_moment is None or retrieved_moment >= latest_moment

    detail = _detail_of(goal)
    history = detail.get("history") if isinstance(detail.get("history"), list) else []
    candidate = dict(goal)
    if applied:
        candidate["current_value"] = number
    derived = derive_status(candidate, now=now)
    history = list(history) + [
        {
            "at": stamp,
            "actor": actor_text,
            "action": "measurement_recorded",
            "measurement_id": measurement_id,
            "value": number,
            "method": method_text,
            "retrieved_at": retrieved_text,
            "period_start": start,
            "period_end": end,
            "formula": formula_text,
            "applied_to_current": applied,
            "status": derived["status"],
        }
    ]
    detail["history"] = history

    if applied:
        conn.execute(
            """
            UPDATE goals SET current_value = ?, source_status = ?, status = ?,
                detail_json = ?, updated_at = ?
             WHERE goal_id = ?
            """,
            (number, method_text, derived["status"], _dumps(detail), stamp, goal_id),
        )
    else:
        conn.execute(
            """
            UPDATE goals SET status = ?, detail_json = ?, updated_at = ?
             WHERE goal_id = ?
            """,
            (derived["status"], _dumps(detail), stamp, goal_id),
        )
    audit.record(
        conn,
        "goals.measurement.recorded",
        actor=actor_text,
        entity_type="goal",
        entity_id=goal_id,
        detail={
            "measurement_id": measurement_id,
            "value": number,
            "method": method_text,
            "retrieved_at": retrieved_text,
            "period_start": start,
            "period_end": end,
            "applied_to_current": applied,
            "status": derived["status"],
        },
    )
    conn.commit()
    measurement = _measurement_dict(
        dict(
            conn.execute(
                "SELECT * FROM goal_measurements WHERE measurement_id = ?", (measurement_id,)
            ).fetchone()
        )
    )
    return {
        "goal": get_goal(conn, goal_id, now=now),
        "measurement": measurement,
        "applied_to_current": applied,
    }


def record_from_analytics(
    conn: sqlite3.Connection,
    goal_id: str,
    *,
    metric: str = "",
    platform: str = "",
    day_from: str = "",
    day_to: str = "",
    notes: object = "",
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Derive one measurement from stored ``analytics_observations`` and record it.

    * No stored observation for the metric in the window → nothing is written; the goal's
      value stays missing (``recorded: False``, ``missing: True``).
    * Rows from more than one source (``api`` + ``manual``) → refused: a goal measurement
      carries a single provenance.
    * Count metrics (unit ``count``) are summed; every other unit is averaged. Per-query
      slices are excluded so a search term is not double-counted into the total.
    """
    goal = _require(conn, goal_id)
    name = _text(metric or goal.get("metric"), 80).lower()
    if not name:
        raise _field_error("metric", "name a metric from the analytics allow-list")
    if name not in analytics_store.METRICS:
        raise _field_error(
            "metric",
            f"metric {name!r} is not in the analytics allow-list "
            f"({', '.join(analytics_store.metric_names())}); record this goal manually instead",
        )
    platform_text = _text(platform, 40).lower()
    try:
        agg = analytics_store.aggregate(
            conn,
            name,
            platform=platform_text,
            day_from=_text(day_from, 10),
            day_to=_text(day_to, 10),
            item_only=False,
            totals_only=True,
        )
    except analytics_store.AnalyticsError as exc:
        raise GoalError(str(exc), code="validation") from None
    if int(agg.get("n") or 0) == 0:
        return {
            "recorded": False,
            "missing": True,
            "reason": (
                f"no stored {name} observation exists in the requested window"
                f"{' for platform ' + platform_text if platform_text else ''}; nothing was written "
                "and the goal's value stays missing"
            ),
            "goal": get_goal(conn, goal_id, now=now),
        }
    sources = list(agg.get("sources") or [])
    if len(sources) != 1:
        raise GoalError(
            f"the stored {name} observations mix sources ({', '.join(sources) or 'unknown'}); "
            "a goal measurement records one provenance — narrow the platform or record manually",
            code="conflict",
        )
    source_name = sources[0]
    unit = str(agg.get("unit") or "")
    aggregation = "sum" if unit == "count" else "mean"
    value = float(agg["sum"] if aggregation == "sum" else agg["mean"])
    first_day = str(agg.get("first_day") or "")
    last_day = str(agg.get("last_day") or "")
    formula = (
        f"{aggregation} of {int(agg['n'])} stored {name} observation(s) from {first_day} to "
        f"{last_day} (platform {platform_text or 'any'}, source {source_name}); "
        "excludes per-query slices"
    )
    period_start = first_day if first_day and last_day else ""
    period_end = last_day if first_day and last_day else ""
    result = record_measurement(
        conn,
        goal_id,
        value=value,
        method=source_name if source_name in METHODS else "manual",
        period_start=period_start,
        period_end=period_end,
        formula=formula,
        source_ref=f"analytics_observations:{name}" + (f":{platform_text}" if platform_text else ""),
        notes=notes,
        actor=actor,
        now=now,
    )
    result.update(
        {
            "recorded": True,
            "missing": False,
            "aggregation": aggregation,
            "n": int(agg["n"]),
            "sources": sources,
        }
    )
    return result
