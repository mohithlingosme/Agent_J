"""Analytics event instrumentation (spec §14.3, §14.5; FR-059, FR-062).

The event log is append-only (enforced by triggers in schema v17): a correction is a new
event, never a rewrite. Every event carries the fields §14.3 requires — event ID,
timestamp, timezone, brand, content ID, channel, campaign/UTM, source and schema version —
and :func:`event_completeness` reports which of them are actually present.

Two rules are enforced at write time:

* **No personal data.** Detail keys that would identify a visitor (email, phone, cookie,
  IP address, token, …) are refused — the event log measures the workflow, not people.
* **No guessing.** Required fields for an event type are checked; a missing one is a
  validation error, not an empty string that later looks like a zero.

Cost is traceable: :func:`cost_for_content` reads the real ledger rows
(``budget_ledger.parent_id`` or ``detail_json.content_id``) and reports ``None`` — not
zero — when no ledger row exists, because "no cost recorded" and "zero cost" differ.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from lexbrief.analytics import store
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

EVENT_SCHEMA_VERSION = "1"

#: The 31 event types of §14.3 (kept in step with the schema v17 CHECK constraint).
EVENT_TYPES: tuple[str, ...] = (
    "topic_discovered",
    "topic_ranked",
    "topic_selected",
    "topic_rejected",
    "dossier_created",
    "dossier_verified",
    "brief_created",
    "draft_created",
    "draft_versioned",
    "qc_passed",
    "qc_failed",
    "review_requested",
    "review_approved",
    "review_rejected",
    "scheduled",
    "queued",
    "submitted",
    "accepted",
    "verified_published",
    "publication_removed",
    "publication_corrected",
    "analytics_snapshot_collected",
    "website_page_viewed",
    "website_page_engaged",
    "website_page_clicked",
    "website_page_converted",
    "newsletter_subscribed",
    "newsletter_unsubscribed",
    "ai_visibility_test_executed",
    "source_crawler_request",
    "tool_model_call_cost",
)

#: The topic-to-publication funnel stages in order (FR-059).
WORKFLOW_STAGES: tuple[str, ...] = (
    "topic_selected",
    "dossier_verified",
    "brief_created",
    "draft_created",
    "qc_passed",
    "review_approved",
    "scheduled",
    "verified_published",
)

#: Types that only make sense with a content ID.
CONTENT_BOUND: frozenset[str] = frozenset(
    {
        "topic_selected",
        "topic_rejected",
        "dossier_created",
        "dossier_verified",
        "brief_created",
        "draft_created",
        "draft_versioned",
        "qc_passed",
        "qc_failed",
        "review_requested",
        "review_approved",
        "review_rejected",
        "scheduled",
        "queued",
        "submitted",
        "accepted",
        "verified_published",
        "publication_removed",
        "publication_corrected",
    }
)

#: Types that only make sense with a channel.
CHANNEL_BOUND: frozenset[str] = frozenset(
    {
        "scheduled",
        "queued",
        "submitted",
        "accepted",
        "verified_published",
        "publication_removed",
        "publication_corrected",
        "website_page_viewed",
        "website_page_engaged",
        "website_page_clicked",
        "website_page_converted",
        "newsletter_subscribed",
        "newsletter_unsubscribed",
        "analytics_snapshot_collected",
        "source_crawler_request",
        "ai_visibility_test_executed",
    }
)

#: Detail keys each type must carry (checked by record_event and event_completeness).
DETAIL_REQUIRED: dict[str, tuple[str, ...]] = {
    "publication_corrected": ("reason",),
    "website_page_converted": ("conversion_type",),
    "source_crawler_request": ("user_agent",),
    "ai_visibility_test_executed": ("prompt", "output_ref"),
    "tool_model_call_cost": ("cost_inr",),
    "topic_rejected": ("reason",),
    "qc_failed": ("failed_checks",),
    "review_rejected": ("reason",),
}

#: Detail keys that would carry personal data — refused at write time.
FORBIDDEN_DETAIL_KEYS: frozenset[str] = frozenset(
    {
        "email",
        "email_address",
        "phone",
        "phone_number",
        "full_name",
        "name_of_person",
        "address",
        "password",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "client_secret",
        "cookie",
        "cookies",
        "ip",
        "ip_address",
        "api_key",
        "authorization",
    }
)


class EventError(store.AnalyticsError):
    """An event was refused; ``code`` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _require_event_type(event_type: object) -> str:
    name = str(event_type or "").strip()
    if name not in EVENT_TYPES:
        raise EventError("unknown_event_type", f"unknown analytics event type: {name!r}")
    return name


def _check_timestamp(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise EventError("occurred_at_required", "an event needs an occurred_at timestamp")
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EventError("bad_timestamp", f"occurred_at is not ISO-8601: {raw!r}") from exc
    if moment.tzinfo is None:
        raise EventError(
            "timezone_required",
            "occurred_at must carry an offset (or Z); a naive time is not a moment",
        )
    return raw


def _scan_detail(value: Any, path: str = "detail") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            lowered = str(key).strip().lower()
            if lowered in FORBIDDEN_DETAIL_KEYS:
                raise EventError(
                    "personal_data",
                    f"analytics detail may not carry personal data ({path}.{key})",
                )
            _scan_detail(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _scan_detail(item, f"{path}[{index}]")


def _text(value: object, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, sort_keys=True, ensure_ascii=False, default=str)


def _hydrate(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    raw = data.pop("detail_json", "{}")
    try:
        data["detail"] = json.loads(raw) if isinstance(raw, str) and raw else {}
    except json.JSONDecodeError:
        data["detail"] = {}
    data["detail_json"] = raw
    return data


def record_event(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    occurred_at: str = "",
    timezone: str = "UTC",
    brand: str = "mohiths-brief",
    content_id: str = "",
    channel: str = "",
    campaign: str = "",
    utm_source: str = "",
    utm_medium: str = "",
    utm_campaign: str = "",
    source: str = "",
    detail: Mapping[str, Any] | None = None,
    event_id: str = "",
    schema_version: str = EVENT_SCHEMA_VERSION,
    now: str | None = None,
) -> dict[str, Any]:
    """Append one workflow or channel event. Duplicates are refused, not merged."""
    name = _require_event_type(event_type)
    stamp = _check_timestamp(occurred_at)
    zone = _text(timezone, 60) or "UTC"
    mark = _text(brand, 80)
    if not mark:
        raise EventError("brand_required", "an event needs a brand")
    fields = {
        "content_id": _text(content_id, 120),
        "channel": _text(channel, 60),
    }
    if name in CONTENT_BOUND and not fields["content_id"]:
        raise EventError("content_id_required", f"{name} requires a content_id")
    if name in CHANNEL_BOUND and not fields["channel"]:
        raise EventError("channel_required", f"{name} requires a channel")
    payload: dict[str, Any] = dict(detail or {})
    if not isinstance(payload, Mapping):
        raise EventError("bad_detail", "detail must be a mapping")
    _scan_detail(payload)
    for key in DETAIL_REQUIRED.get(name, ()):
        value = payload.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise EventError("detail_required", f"{name} requires detail.{key}")
    payload_text = _dumps(payload)
    ident = _text(event_id, 80) or deterministic_id(
        "aev", name, stamp, fields["content_id"], fields["channel"], _text(source, 120), payload_text
    )
    created_at = now or utc_now()
    try:
        conn.execute(
            """
            INSERT INTO analytics_events (
                event_id, event_type, occurred_at, timezone, brand, content_id, channel,
                campaign, utm_source, utm_medium, utm_campaign, source, schema_version,
                detail_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ident,
                name,
                stamp,
                zone,
                mark,
                fields["content_id"],
                fields["channel"],
                _text(campaign, 120),
                _text(utm_source, 120),
                _text(utm_medium, 120),
                _text(utm_campaign, 120),
                _text(source, 120),
                _text(schema_version, 20) or EVENT_SCHEMA_VERSION,
                payload_text,
                created_at,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise EventError(
            "duplicate_event", f"event {ident} already exists; the event log is append-only"
        ) from exc
    conn.commit()
    row = conn.execute("SELECT * FROM analytics_events WHERE event_id = ?", (ident,)).fetchone()
    data = _hydrate(row)
    data["created"] = True
    return data


def get_event(conn: sqlite3.Connection, event_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM analytics_events WHERE event_id = ?", (str(event_id or ""),)
    ).fetchone()
    return _hydrate(row) if row is not None else None


def list_events(
    conn: sqlite3.Connection,
    *,
    event_type: str = "",
    content_id: str = "",
    channel: str = "",
    since: str = "",
    until: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if event_type:
        clauses.append("event_type = ?")
        params.append(_require_event_type(event_type))
    if content_id:
        clauses.append("content_id = ?")
        params.append(_text(content_id, 120))
    if channel:
        clauses.append("channel = ?")
        params.append(_text(channel, 60))
    if since:
        clauses.append("occurred_at >= ?")
        params.append(_text(since, 40))
    if until:
        clauses.append("occurred_at <= ?")
        params.append(_text(until, 40))
    params.append(max(1, int(limit)))
    rows = conn.execute(
        f"SELECT * FROM analytics_events WHERE {' AND '.join(clauses)} "
        "ORDER BY occurred_at, event_id LIMIT ?",
        tuple(params),
    ).fetchall()
    return [_hydrate(row) for row in rows]


def missing_fields(event: Mapping[str, Any]) -> list[str]:
    """The required fields this stored event lacks (empty list = complete)."""
    name = str(event.get("event_type") or "")
    missing: list[str] = []
    base = ("event_id", "event_type", "occurred_at", "timezone", "brand", "schema_version")
    for field in base:
        if not str(event.get(field) or "").strip():
            missing.append(field)
    if name in CONTENT_BOUND and not str(event.get("content_id") or "").strip():
        missing.append("content_id")
    if name in CHANNEL_BOUND and not str(event.get("channel") or "").strip():
        missing.append("channel")
    detail = event.get("detail")
    if not isinstance(detail, Mapping):
        detail = {}
    for key in DETAIL_REQUIRED.get(name, ()):
        value = detail.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(f"detail.{key}")
    return missing


def event_completeness(
    conn: sqlite3.Connection, *, since: str = "", until: str = ""
) -> dict[str, Any]:
    """FR-059 completeness report: share of events carrying every required field, per type,
    plus the topic-to-publication funnel and the drop between consecutive stages."""
    events = list_events(conn, since=since, until=until, limit=1_000_000)
    by_type: dict[str, dict[str, Any]] = {}
    by_type_missing: dict[str, list[str]] = {}
    complete = 0
    for event in events:
        name = event["event_type"]
        bucket = by_type.setdefault(name, {"total": 0, "complete": 0, "incomplete": 0})
        bucket["total"] += 1
        missing = missing_fields(event)
        if missing:
            bucket["incomplete"] += 1
            seen = by_type_missing.setdefault(name, [])
            for field in missing:
                if field not in seen:
                    seen.append(field)
        else:
            bucket["complete"] += 1
            complete += 1
    total = len(events)
    funnel_counts: dict[str, int] = {}
    funnel_rates: dict[str, float | None] = {}
    for stage in WORKFLOW_STAGES:
        ids = {
            event["content_id"]
            for event in events
            if event["event_type"] == stage and event.get("content_id")
        }
        funnel_counts[stage] = len(ids)
        first = funnel_counts[WORKFLOW_STAGES[0]]
        funnel_rates[stage] = (round(len(ids) / first, 4) if first else None)
    dropoffs: list[dict[str, Any]] = []
    for previous, following in zip(WORKFLOW_STAGES, WORKFLOW_STAGES[1:]):
        before = funnel_counts[previous]
        after = funnel_counts[following]
        dropoffs.append(
            {
                "from": previous,
                "to": following,
                "before": before,
                "after": after,
                "dropped": before - after,
                "retention_rate": (round(after / before, 4) if before else None),
            }
        )
    return {
        "total": total,
        "complete": complete,
        "incomplete": total - complete,
        "completeness_rate": (round(complete / total, 4) if total else None),
        "by_type": dict(sorted(by_type.items())),
        "missing_required": dict(sorted(by_type_missing.items())),
        "funnel": {
            "stages": list(WORKFLOW_STAGES),
            "counts": funnel_counts,
            "rates": funnel_rates,
            "dropoffs": dropoffs,
        },
        "window": {"since": since, "until": until},
        "event_schema_version": EVENT_SCHEMA_VERSION,
    }


def cost_for_content(conn: sqlite3.Connection, content_id: str) -> dict[str, Any]:
    """Traceable cost for one content item: real ledger rows only.

    ``cost_inr`` is ``None`` when no ledger row carries the content ID — a missing cost is
    reported as missing, never as zero. Local agent runs (``agent_runs``) cost ₹0 by the
    budget rule and are counted separately so a zero is a measured zero.
    """
    key = _text(content_id, 120)
    if not key:
        raise EventError("content_id_required", "cost_for_content needs a content_id")
    ledger_rows = conn.execute("SELECT * FROM budget_ledger ORDER BY created_at, entry_id").fetchall()
    entries: list[dict[str, Any]] = []
    total_inr = 0.0
    for row in ledger_rows:
        data = dict(row)
        detail: Mapping[str, Any] = {}
        raw = data.get("detail_json")
        if isinstance(raw, str) and raw:
            try:
                loaded = json.loads(raw)
                detail = loaded if isinstance(loaded, Mapping) else {}
            except json.JSONDecodeError:
                detail = {}
        if data.get("parent_id") == key or str(detail.get("content_id") or "") == key:
            inr = float(data.get("inr") or 0.0)
            total_inr += inr
            entries.append(
                {
                    "entry_id": data.get("entry_id"),
                    "provider": data.get("provider"),
                    "model": data.get("model"),
                    "workflow": data.get("workflow"),
                    "inr": inr,
                    "created_at": data.get("created_at"),
                }
            )
    local_runs = conn.execute(
        "SELECT COUNT(*) AS n FROM agent_runs WHERE item_id = ?", (key,)
    ).fetchone()
    local_calls = int(local_runs["n"] or 0) if local_runs is not None else 0
    available = bool(entries)
    return {
        "content_id": key,
        "entries": len(entries),
        "cost_inr": (round(total_inr, 4) if available else None),
        "available": available,
        "ledger_rows": entries,
        "local_model_runs": local_calls,
        "local_cost_inr": 0.0 if local_calls else None,
        "formula": "sum(budget_ledger.inr where parent_id = content_id or detail_json.content_id = content_id)",
        "sources": ["budget_ledger", "agent_runs"],
        "missing_reason": "" if available else "no_ledger_row_for_content",
    }


def record_cost_event(
    conn: sqlite3.Connection,
    *,
    cost_inr: float | int | str,
    occurred_at: str = "",
    content_id: str = "",
    channel: str = "",
    provider: str = "",
    model: str = "",
    source: str = "budget_ledger",
    currency: str = "INR",
    detail: Mapping[str, Any] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Record a ``tool_model_call_cost`` event; the number must be a non-negative amount."""
    try:
        amount = float(cost_inr)
    except (TypeError, ValueError) as exc:
        raise EventError("bad_cost", f"cost_inr is not a number: {cost_inr!r}") from exc
    if amount < 0:
        raise EventError("negative_cost", "cost_inr cannot be negative")
    payload: dict[str, Any] = {
        "cost_inr": round(amount, 4),
        "currency": _text(currency, 8) or "INR",
        "provider": _text(provider, 80),
        "model": _text(model, 80),
    }
    if detail:
        merged = dict(detail)
        merged.update(payload)
        payload = merged
    return record_event(
        conn,
        "tool_model_call_cost",
        occurred_at=occurred_at,
        content_id=content_id,
        channel=channel,
        source=source,
        detail=payload,
        now=now,
    )


def timeline_for_content(conn: sqlite3.Connection, content_id: str) -> list[dict[str, Any]]:
    """Every event for one content item, oldest first, with its §14.3 fields intact."""
    return list_events(conn, content_id=content_id, limit=100_000)


def stage_latency_hours(conn: sqlite3.Connection, content_id: str) -> dict[str, Any]:
    """Hours between the first and the verified-publication event for one item (research-to-publish latency)."""
    events = timeline_for_content(conn, content_id)
    if not events:
        return {"content_id": content_id, "available": False, "hours": None, "missing_reason": "no_events"}
    start = None
    end = None
    for event in events:
        moment = datetime.fromisoformat(str(event["occurred_at"]).replace("Z", "+00:00"))
        if event["event_type"] in ("topic_selected", "topic_discovered") and start is None:
            start = moment
        if event["event_type"] == "verified_published":
            end = moment
    if start is None or end is None:
        return {
            "content_id": content_id,
            "available": False,
            "hours": None,
            "missing_reason": "incomplete_timeline",
        }
    return {
        "content_id": content_id,
        "available": True,
        "hours": round((end - start).total_seconds() / 3600.0, 4),
        "missing_reason": "",
    }


def event_types_by_source(events: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Group event types by source label (used by the completeness report)."""
    grouped: dict[str, set[str]] = {}
    for event in events:
        grouped.setdefault(str(event.get("source") or ""), set()).add(str(event.get("event_type")))
    return {key: sorted(value) for key, value in sorted(grouped.items())}
