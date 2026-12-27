"""Phase 7 experiment registry (MB7-04).

An experiment is a stated question: what is hypothesised, what is varied (a format, a pillar,
a platform or two named variants), the metric it will be judged on, and the smallest sample at
which a conclusion is allowed. Nothing in this module computes a winner — that is
:mod:`lexbrief.studio.performance`, which reads stored observations and refuses below
``minimum_n``. This module only stores, validates and histories the record.

Every write appends an entry to the experiment's ``detail_json`` history and to the hash-chained
audit log. Reads never write.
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
from lexbrief.studio.formats import FORMATS
from lexbrief.studio.publishing import PLATFORMS

__all__ = [
    "STATUSES",
    "STATUS_LABELS",
    "ExperimentError",
    "create_experiment",
    "get_experiment",
    "list_experiments",
    "update_experiment",
    "delete_experiment",
]

STATUSES: tuple[str, ...] = ("planned", "running", "completed", "abandoned")

STATUS_LABELS: dict[str, str] = {
    "planned": "Planned",
    "running": "Running",
    "completed": "Completed",
    "abandoned": "Abandoned",
}

_MAX_SHORT = 200
_MAX_LONG = 4000
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UNSET = object()

_EDITABLE = (
    "name",
    "hypothesis",
    "status",
    "pillar_slug",
    "format",
    "platform",
    "metric",
    "minimum_n",
    "variant_a",
    "variant_b",
    "started_at",
    "ended_at",
    "outcome",
    "conclusion",
)


class ExperimentError(ValueError):
    """An experiment action that cannot be carried out as asked. Carries a stable code."""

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


def _text(value: object, limit: int = _MAX_SHORT) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _field_error(field: str, message: str, *, code: str = "validation") -> ExperimentError:
    return ExperimentError(message, code=code, errors=[{"field": field, "message": message}])


def _now_moment(now: datetime | str | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    parsed = _parse_moment(now)
    return parsed or datetime.now(timezone.utc)


def _parse_moment(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _stamp(now: datetime | str | None) -> str:
    return _now_moment(now).isoformat(timespec="seconds")


def _loads(text: object, fallback: Any) -> Any:
    try:
        return json.loads(str(text or ""))
    except ValueError:
        return fallback


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _detail_of(row: Mapping[str, Any]) -> dict[str, Any]:
    detail = _loads(row["detail_json"], {})
    return detail if isinstance(detail, dict) else {}


def _history_of(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    history = _detail_of(row).get("history")
    return [entry for entry in history if isinstance(entry, dict)] if isinstance(history, list) else []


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


def _minimum_n(value: object) -> int:
    if isinstance(value, bool) or value is None:
        raise _field_error("minimum_n", "minimum_n must be a whole number of at least 1")
    if isinstance(value, str) and not value.strip():
        return 5
    if isinstance(value, float) and not value.is_integer():
        raise _field_error("minimum_n", "minimum_n must be a whole number of at least 1")
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise _field_error("minimum_n", "minimum_n must be a whole number of at least 1") from None
    if number < 1:
        raise _field_error("minimum_n", "minimum_n must be at least 1")
    if number > 100000:
        raise _field_error("minimum_n", "minimum_n must be at most 100000")
    return number


def _clean_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    """Validate every supplied field and return the normalised record."""
    out: dict[str, Any] = {}
    name = _text(data.get("name"))
    if not name:
        raise _field_error("name", "an experiment needs a name")
    if len(str(data.get("name") or "").strip()) > _MAX_SHORT:
        raise _field_error("name", f"name must be at most {_MAX_SHORT} characters")
    out["name"] = name
    out["hypothesis"] = _text(data.get("hypothesis"), _MAX_LONG)
    status = _text(data.get("status"), 20).lower() or "planned"
    if status not in STATUSES:
        raise _field_error(
            "status", f"status must be one of {', '.join(STATUSES)}"
        )
    out["status"] = status
    pillar = _text(data.get("pillar_slug"), 60).lower()
    if pillar and not _SLUG_RE.match(pillar):
        raise _field_error(
            "pillar_slug",
            "pillar_slug must use only lowercase letters, digits and hyphens, such as law-public-policy",
        )
    out["pillar_slug"] = pillar
    fmt = _text(data.get("format"), 60).lower()
    if fmt and fmt not in FORMATS:
        raise _field_error(
            "format", f"format must be one of the eleven formats: {', '.join(FORMATS)}"
        )
    out["format"] = fmt
    platform = _text(data.get("platform"), 30).lower()
    if platform and platform not in PLATFORMS:
        raise _field_error(
            "platform", f"platform must be one of: {', '.join(PLATFORMS)}"
        )
    out["platform"] = platform
    metric = _text(data.get("metric"), 80).lower()
    if metric and metric not in analytics_store.METRICS:
        raise _field_error(
            "metric",
            f"metric must be one of the stored analytics metrics: "
            f"{', '.join(analytics_store.metric_names())}",
        )
    out["metric"] = metric
    out["minimum_n"] = _minimum_n(data.get("minimum_n", 5))
    out["variant_a"] = _text(data.get("variant_a"), 120)
    out["variant_b"] = _text(data.get("variant_b"), 120)
    started_at = _check_date(data.get("started_at"), "started_at")
    ended_at = _check_date(data.get("ended_at"), "ended_at")
    if started_at and ended_at and ended_at < started_at:
        raise _field_error("ended_at", "ended_at must not be before started_at")
    out["started_at"] = started_at
    out["ended_at"] = ended_at
    out["outcome"] = _text(data.get("outcome"), 80)
    out["conclusion"] = _text(data.get("conclusion"), _MAX_LONG)
    return out


def _row(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def _hydrate(row: Mapping[str, Any]) -> dict[str, Any]:
    detail = _detail_of(row)
    history = _history_of(row)
    status = str(row.get("status") or "planned")
    return {
        "experiment_id": str(row["experiment_id"]),
        "name": str(row.get("name") or ""),
        "hypothesis": str(row.get("hypothesis") or ""),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "pillar_slug": str(row.get("pillar_slug") or ""),
        "format": str(row.get("format") or ""),
        "platform": str(row.get("platform") or ""),
        "metric": str(row.get("metric") or ""),
        "minimum_n": int(row.get("minimum_n") or 5),
        "variant_a": str(row.get("variant_a") or ""),
        "variant_b": str(row.get("variant_b") or ""),
        "started_at": str(row.get("started_at") or ""),
        "ended_at": str(row.get("ended_at") or ""),
        "outcome": str(row.get("outcome") or ""),
        "conclusion": str(row.get("conclusion") or ""),
        "detail": detail,
        "history": history,
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
    }


def create_experiment(
    conn: sqlite3.Connection,
    *,
    name: object,
    hypothesis: object = "",
    status: object = "planned",
    pillar_slug: object = "",
    format: object = "",
    platform: object = "",
    metric: object = "",
    minimum_n: object = 5,
    variant_a: object = "",
    variant_b: object = "",
    started_at: object = "",
    ended_at: object = "",
    outcome: object = "",
    conclusion: object = "",
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Create one experiment row. Rejects invalid fields; writes history and audit."""
    clean = _clean_fields(
        {
            "name": name,
            "hypothesis": hypothesis,
            "status": status,
            "pillar_slug": pillar_slug,
            "format": format,
            "platform": platform,
            "metric": metric,
            "minimum_n": minimum_n,
            "variant_a": variant_a,
            "variant_b": variant_b,
            "started_at": started_at,
            "ended_at": ended_at,
            "outcome": outcome,
            "conclusion": conclusion,
        }
    )
    stamp = _stamp(now)
    who = _text(actor, 80) or "owner"
    today = _now_moment(now).date().isoformat()
    if clean["status"] == "running" and not clean["started_at"]:
        clean["started_at"] = today
    if clean["status"] in ("completed", "abandoned") and not clean["ended_at"]:
        clean["ended_at"] = today
    base_id = deterministic_id(
        "exp", clean["name"], clean["format"], clean["platform"], clean["metric"], stamp, who
    )
    experiment_id = base_id
    suffix = 2
    while _row(conn, experiment_id) is not None:
        experiment_id = f"{base_id}-{suffix}"
        suffix += 1
    detail = {
        "history": [
            {
                "at": stamp,
                "actor": who,
                "action": "created",
                "status": clean["status"],
            }
        ]
    }
    conn.execute(
        """
        INSERT INTO experiments (
            experiment_id, name, hypothesis, status, pillar_slug, "format", platform,
            metric, minimum_n, variant_a, variant_b, started_at, ended_at, outcome,
            conclusion, detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            experiment_id,
            clean["name"],
            clean["hypothesis"],
            clean["status"],
            clean["pillar_slug"],
            clean["format"],
            clean["platform"],
            clean["metric"],
            clean["minimum_n"],
            clean["variant_a"],
            clean["variant_b"],
            clean["started_at"],
            clean["ended_at"],
            clean["outcome"],
            clean["conclusion"],
            _dumps(detail),
            stamp,
            stamp,
        ),
    )
    audit.record(
        conn,
        "experiments.experiment.created",
        actor=who,
        entity_type="experiment",
        entity_id=experiment_id,
        detail={"name": clean["name"], "status": clean["status"], "metric": clean["metric"]},
        created_at=stamp,
    )
    conn.commit()
    return get_experiment(conn, experiment_id)  # type: ignore[return-value]


def get_experiment(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any] | None:
    row = _row(conn, _text(experiment_id, 80))
    return _hydrate(row) if row is not None else None


def list_experiments(
    conn: sqlite3.Connection,
    *,
    status: str = "",
    platform: str = "",
    metric: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    status_text = _text(status, 20).lower()
    if status_text:
        if status_text not in STATUSES:
            raise _field_error("status", f"status must be one of {', '.join(STATUSES)}")
        clauses.append("status = ?")
        params.append(status_text)
    platform_text = _text(platform, 30).lower()
    if platform_text:
        clauses.append("platform = ?")
        params.append(platform_text)
    metric_text = _text(metric, 80).lower()
    if metric_text:
        clauses.append("metric = ?")
        params.append(metric_text)
    cap = max(1, min(int(limit or 200), 1000))
    rows = conn.execute(
        f"SELECT * FROM experiments WHERE {' AND '.join(clauses)}"
        " ORDER BY CASE WHEN status = 'running' THEN 0 WHEN status = 'planned' THEN 1"
        " WHEN status = 'completed' THEN 2 ELSE 3 END, created_at DESC, experiment_id"
        f" LIMIT {cap}",
        tuple(params),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def update_experiment(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    name: object = _UNSET,
    hypothesis: object = _UNSET,
    status: object = _UNSET,
    pillar_slug: object = _UNSET,
    format: object = _UNSET,
    platform: object = _UNSET,
    metric: object = _UNSET,
    minimum_n: object = _UNSET,
    variant_a: object = _UNSET,
    variant_b: object = _UNSET,
    started_at: object = _UNSET,
    ended_at: object = _UNSET,
    outcome: object = _UNSET,
    conclusion: object = _UNSET,
    actor: str = "owner",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Change supplied fields, append a history entry and audit the diff."""
    key = _text(experiment_id, 80)
    row = _row(conn, key)
    if row is None:
        raise ExperimentError(f"no experiment {key!r}", code="not_found")
    current = _hydrate(row)
    snapshot = {name: current[name] for name in _EDITABLE}
    supplied = {
        "name": name,
        "hypothesis": hypothesis,
        "status": status,
        "pillar_slug": pillar_slug,
        "format": format,
        "platform": platform,
        "metric": metric,
        "minimum_n": minimum_n,
        "variant_a": variant_a,
        "variant_b": variant_b,
        "started_at": started_at,
        "ended_at": ended_at,
        "outcome": outcome,
        "conclusion": conclusion,
    }
    for field, value in supplied.items():
        if value is not _UNSET:
            snapshot[field] = value
    clean = _clean_fields(snapshot)
    stamp = _stamp(now)
    who = _text(actor, 80) or "owner"
    today = _now_moment(now).date().isoformat()
    previous_status = current["status"]
    if clean["status"] != previous_status:
        if clean["status"] == "running" and not clean["started_at"]:
            clean["started_at"] = today
        if clean["status"] in ("completed", "abandoned") and not clean["ended_at"]:
            clean["ended_at"] = today
    changes: dict[str, dict[str, Any]] = {}
    for field in _EDITABLE:
        if clean[field] != current[field]:
            changes[field] = {"from": current[field], "to": clean[field]}
    if not changes:
        raise _field_error("changes", "the update did not change any experiment field")
    detail = dict(current["detail"])
    history = list(current["history"])
    entry: dict[str, Any] = {
        "at": stamp,
        "actor": who,
        "action": "updated",
        "changes": changes,
    }
    if "status" in changes:
        entry["status_transition"] = {"from": previous_status, "to": clean["status"]}
    history.append(entry)
    detail["history"] = history
    conn.execute(
        """
        UPDATE experiments SET
            name = ?, hypothesis = ?, status = ?, pillar_slug = ?, "format" = ?,
            platform = ?, metric = ?, minimum_n = ?, variant_a = ?, variant_b = ?,
            started_at = ?, ended_at = ?, outcome = ?, conclusion = ?, detail_json = ?,
            updated_at = ?
          WHERE experiment_id = ?
        """,
        (
            clean["name"],
            clean["hypothesis"],
            clean["status"],
            clean["pillar_slug"],
            clean["format"],
            clean["platform"],
            clean["metric"],
            clean["minimum_n"],
            clean["variant_a"],
            clean["variant_b"],
            clean["started_at"],
            clean["ended_at"],
            clean["outcome"],
            clean["conclusion"],
            _dumps(detail),
            stamp,
            key,
        ),
    )
    audit.record(
        conn,
        "experiments.experiment.updated",
        actor=who,
        entity_type="experiment",
        entity_id=key,
        detail={"changes": sorted(changes)},
        created_at=stamp,
    )
    conn.commit()
    return get_experiment(conn, key)  # type: ignore[return-value]


def delete_experiment(
    conn: sqlite3.Connection, experiment_id: str, *, actor: str = "owner"
) -> dict[str, Any]:
    key = _text(experiment_id, 80)
    row = _row(conn, key)
    if row is None:
        raise ExperimentError(f"no experiment {key!r}", code="not_found")
    stamp = utc_now()
    conn.execute("DELETE FROM experiments WHERE experiment_id = ?", (key,))
    audit.record(
        conn,
        "experiments.experiment.deleted",
        actor=_text(actor, 80) or "owner",
        entity_type="experiment",
        entity_id=key,
        detail={"name": str(row.get("name") or "")},
        created_at=stamp,
    )
    conn.commit()
    return {"deleted": True, "experiment_id": key}
