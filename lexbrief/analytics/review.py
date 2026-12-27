"""Editorial analytics stage 0–1: dashboards, traceable reviews and rule-based recommendations.

Stage 0 (spec §14.7) — describe what happened without guessing:

* :func:`channel_dashboard` — observations per platform and metric with first/last day;
* :func:`funnel_report` — topic-to-publication funnel with event completeness (FR-059);
* :func:`topic_format_breakdown` — outcome totals by topic and format;
* :func:`weekly_review` / :func:`monthly_review` — editorial review whose every number
  carries its calculation: formula, source tables and sample size (FR-062). Cost rows read
  the real ledger (via :func:`lexbrief.analytics.events.cost_for_content`), and a missing
  cost is ``None``, not zero.

Stage 1 (FR-062/FR-061 support) — rule-based recommendations stored in
``analytics_recommendations`` with a plain-language explanation, the evidence numbers, the
sample size, and an owner decision (``open`` → ``accepted``/``dismissed``). A rule never
fires below ``minimum_n``; the withheld subjects are listed instead.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.analytics import cohorts, events, store, visibility
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

DECISIONS: tuple[str, ...] = ("accepted", "dismissed")


class ReviewError(store.AnalyticsError):
    """A review or recommendation operation was refused; ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _loads(text: Any, fallback: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not isinstance(text, str) or not text:
        return fallback
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return fallback


def _calc(formula: str, sources: Sequence[str], n: int, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"formula": formula, "sources": list(sources), "n": int(n)}
    payload.update(extra)
    return payload


# --------------------------------------------------------------------------- stage 0


def channel_dashboard(
    conn: sqlite3.Connection, *, day_from: str = "", day_to: str = ""
) -> dict[str, Any]:
    """What each channel has actually recorded: sums per platform+metric with their days."""
    clauses = ["1 = 1"]
    params: list[Any] = []
    if day_from:
        clauses.append("day >= ?")
        params.append(store.require_day(day_from))
    if day_to:
        clauses.append("day <= ?")
        params.append(store.require_day(day_to))
    rows = conn.execute(
        "SELECT platform, metric, COUNT(*) AS observations, SUM(value) AS total, "
        "MIN(day) AS first_day, MAX(day) AS last_day FROM analytics_observations "
        f"WHERE {' AND '.join(clauses)} GROUP BY platform, metric ORDER BY platform, metric",
        tuple(params),
    ).fetchall()
    platforms: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row["platform"])
        bucket = platforms.setdefault(name, {"platform": name, "metrics": {}, "observations": 0})
        metric = str(row["metric"])
        spec = store.METRICS.get(metric, {})
        bucket["metrics"][metric] = {
            "observations": int(row["observations"] or 0),
            "total": round(float(row["total"] or 0.0), 4),
            "first_day": row["first_day"] or "",
            "last_day": row["last_day"] or "",
            "unit": spec.get("unit", ""),
            "meaning": spec.get("meaning", ""),
            "formula": "SUM(value) over analytics_observations rows for this platform and metric",
        }
        bucket["observations"] += int(row["observations"] or 0)
    return {
        "platforms": platforms,
        "window": {"from": day_from, "to": day_to},
        "calculation": _calc(
            "SUM(value) grouped by platform and metric",
            ["analytics_observations"],
            sum(bucket["observations"] for bucket in platforms.values()),
        ),
    }


def funnel_report(conn: sqlite3.Connection, *, since: str = "", until: str = "") -> dict[str, Any]:
    """Topic-to-publication funnel plus event completeness for the same window (FR-059)."""
    completeness = events.event_completeness(conn, since=since, until=until)
    return {
        "completeness": {
            "total": completeness["total"],
            "complete": completeness["complete"],
            "incomplete": completeness["incomplete"],
            "completeness_rate": completeness["completeness_rate"],
            "missing_required": completeness["missing_required"],
        },
        "funnel": completeness["funnel"],
        "window": completeness["window"],
        "calculation": _calc(
            "distinct content_id per workflow stage; completeness = events lacking no required field / total events",
            ["analytics_events"],
            completeness["total"],
        ),
    }


def topic_format_breakdown(
    conn: sqlite3.Connection, *, day_from: str = "", day_to: str = ""
) -> dict[str, Any]:
    """Outcome totals by topic and format, using each content item's latest feature row."""
    clauses = ["1 = 1"]
    params: list[Any] = []
    if day_from:
        clauses.append("o.day >= ?")
        params.append(store.require_day(day_from))
    if day_to:
        clauses.append("o.day <= ?")
        params.append(store.require_day(day_to))
    rows = conn.execute(
        """
        SELECT cf.topic, cf.format, o.metric, SUM(o.value) AS total, COUNT(*) AS observations
        FROM (
            SELECT content_id, topic, format FROM content_features cf
            WHERE cf.content_version = (
                SELECT cf2.content_version FROM content_features cf2
                WHERE cf2.content_id = cf.content_id
                ORDER BY CAST(cf2.content_version AS INTEGER) DESC, cf2.content_version DESC
                LIMIT 1
            )
        ) cf
        JOIN analytics_observations o ON o.item_id = cf.content_id
        WHERE """ + " AND ".join(clauses) + " GROUP BY cf.topic, cf.format, o.metric ORDER BY cf.topic, cf.format, o.metric",
        tuple(params),
    ).fetchall()
    topics: dict[str, dict[str, Any]] = {}
    for row in rows:
        topic = str(row["topic"] or "(untitled)")
        shape = str(row["format"] or "(unspecified)")
        bucket = topics.setdefault(topic, {"topic": topic, "formats": {}})
        metric_row = bucket["formats"].setdefault(
            shape, {"format": shape, "metrics": {}, "observations": 0}
        )
        metric = str(row["metric"])
        metric_row["metrics"][metric] = {
            "total": round(float(row["total"] or 0.0), 4),
            "observations": int(row["observations"] or 0),
        }
        metric_row["observations"] += int(row["observations"] or 0)
    return {
        "topics": topics,
        "window": {"from": day_from, "to": day_to},
        "calculation": _calc(
            "SUM(value) grouped by topic, format and metric over the latest content_features version per content_id",
            ["content_features", "analytics_observations"],
            len(rows),
        ),
    }


def cost_summary(conn: sqlite3.Connection, *, day_from: str = "", day_to: str = "") -> dict[str, Any]:
    """Real cost rows from ``budget_ledger`` plus local (₹0) agent runs; missing is None."""
    clauses = ["1 = 1"]
    params: list[Any] = []
    if day_from:
        clauses.append("substr(created_at, 1, 10) >= ?")
        params.append(store.require_day(day_from))
    if day_to:
        clauses.append("substr(created_at, 1, 10) <= ?")
        params.append(store.require_day(day_to))
    rows = conn.execute(
        "SELECT provider, model, workflow, inr, created_at FROM budget_ledger "
        f"WHERE {' AND '.join(clauses)} ORDER BY created_at, entry_id",
        tuple(params),
    ).fetchall()
    by_provider: dict[str, float] = {}
    total = 0.0
    for row in rows:
        amount = float(row["inr"] or 0.0)
        total += amount
        label = str(row["provider"] or "(unknown)")
        by_provider[label] = round(by_provider.get(label, 0.0) + amount, 4)
    run_clauses = ["1 = 1"]
    run_params: list[Any] = []
    if day_from:
        run_clauses.append("substr(created_at, 1, 10) >= ?")
        run_params.append(store.require_day(day_from))
    if day_to:
        run_clauses.append("substr(created_at, 1, 10) <= ?")
        run_params.append(store.require_day(day_to))
    local = conn.execute(
        f"SELECT COUNT(*) AS n FROM agent_runs WHERE {' AND '.join(run_clauses)}",
        tuple(run_params),
    ).fetchone()
    local_runs = int(local["n"] or 0) if local is not None else 0
    return {
        "total_inr": round(total, 4) if rows else None,
        "entries": len(rows),
        "by_provider": by_provider,
        "local_model_runs": local_runs,
        "local_cost_inr": 0.0 if local_runs else None,
        "available": bool(rows),
        "missing_reason": "" if rows else "no_ledger_rows_in_window",
        "calculation": _calc(
            "SUM(budget_ledger.inr) in window; local agent_runs cost 0 by the budget rule",
            ["budget_ledger", "agent_runs"],
            len(rows),
        ),
    }


def weekly_review(
    conn: sqlite3.Connection,
    *,
    period_start: str,
    period_end: str,
    kind: str = "weekly",
    now: str | None = None,
) -> dict[str, Any]:
    """Weekly/monthly editorial review: topic, format, cost and outcome — each with its calculation."""
    start = store.require_day(period_start)
    end = store.require_day(period_end)
    if start > end:
        raise ReviewError("bad_period", "period_start must not be after period_end")
    stamp = now or utc_now()
    feature_rows = conn.execute(
        """
        SELECT cf.content_id, cf.topic, cf.format, cf.published_day, cf.channel
        FROM content_features cf
        WHERE cf.content_version = (
            SELECT cf2.content_version FROM content_features cf2
            WHERE cf2.content_id = cf.content_id
            ORDER BY CAST(cf2.content_version AS INTEGER) DESC, cf2.content_version DESC
            LIMIT 1
        )
        AND cf.published_day >= ? AND cf.published_day <= ?
        ORDER BY cf.published_day, cf.content_id
        """,
        (start, end),
    ).fetchall()
    topics: dict[str, dict[str, Any]] = {}
    formats: dict[str, dict[str, Any]] = {}
    for row in feature_rows:
        topic = str(row["topic"] or "(untitled)")
        shape = str(row["format"] or "(unspecified)")
        item = {
            "content_id": str(row["content_id"]),
            "topic": topic,
            "format": shape,
            "channel": str(row["channel"] or ""),
            "published_day": str(row["published_day"] or ""),
        }
        topics.setdefault(topic, {"topic": topic, "items": []})["items"].append(item)
        formats.setdefault(shape, {"format": shape, "items": []})["items"].append(item)
    observations = conn.execute(
        "SELECT metric, COUNT(*) AS observations, SUM(value) AS total FROM analytics_observations "
        "WHERE day >= ? AND day <= ? GROUP BY metric ORDER BY metric",
        (start, end),
    ).fetchall()
    outcome_metrics: dict[str, Any] = {}
    for row in observations:
        name = str(row["metric"])
        spec = store.METRICS.get(name, {})
        outcome_metrics[name] = {
            "total": round(float(row["total"] or 0.0), 4),
            "observations": int(row["observations"] or 0),
            "unit": spec.get("unit", ""),
            "formula": "SUM(value) over analytics_observations in the period",
        }
    costs = cost_summary(conn, day_from=start, day_to=end)
    cost_events = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CAST(json_extract(detail_json, '$.cost_inr') AS REAL)) AS total "
        "FROM analytics_events WHERE event_type = 'tool_model_call_cost' "
        "AND substr(occurred_at, 1, 10) >= ? AND substr(occurred_at, 1, 10) <= ?",
        (start, end),
    ).fetchone()
    cost_events_n = int(cost_events["n"] or 0) if cost_events is not None else 0
    cost_events_total = (
        round(float(cost_events["total"] or 0.0), 4) if cost_events_n else None
    )
    report: dict[str, Any] = {
        "kind": str(kind or "weekly"),
        "period_start": start,
        "period_end": end,
        "generated_at": stamp,
        "sections": {
            "topics": {
                "rows": [
                    {
                        "topic": bucket["topic"],
                        "items": len(bucket["items"]),
                        "content_ids": [item["content_id"] for item in bucket["items"]],
                    }
                    for bucket in sorted(topics.values(), key=lambda b: b["topic"])
                ],
                "calculation": _calc(
                    "count of content_features rows (latest version) with published_day in the period, grouped by topic",
                    ["content_features"],
                    len(feature_rows),
                ),
            },
            "formats": {
                "rows": [
                    {
                        "format": bucket["format"],
                        "items": len(bucket["items"]),
                        "content_ids": [item["content_id"] for item in bucket["items"]],
                    }
                    for bucket in sorted(formats.values(), key=lambda b: b["format"])
                ],
                "calculation": _calc(
                    "count of content_features rows (latest version) with published_day in the period, grouped by format",
                    ["content_features"],
                    len(feature_rows),
                ),
            },
            "cost": {
                "total_inr": costs["total_inr"],
                "entries": costs["entries"],
                "by_provider": costs["by_provider"],
                "local_model_runs": costs["local_model_runs"],
                "local_cost_inr": costs["local_cost_inr"],
                "available": costs["available"],
                "missing_reason": costs["missing_reason"],
                "cost_events": cost_events_n,
                "cost_events_inr": cost_events_total,
                "per_content": [
                    {
                        "content_id": str(row["content_id"]),
                        "cost_inr": events.cost_for_content(conn, str(row["content_id"]))["cost_inr"],
                    }
                    for row in feature_rows
                ],
                "calculation": _calc(
                    "SUM(budget_ledger.inr) in period; tool_model_call_cost events summed from detail.cost_inr; per-item ledger match on parent_id or detail.content_id",
                    ["budget_ledger", "analytics_events", "agent_runs"],
                    costs["entries"],
                ),
            },
            "outcomes": {
                "metrics": outcome_metrics,
                "calculation": _calc(
                    "SUM(value) per metric over analytics_observations in the period",
                    ["analytics_observations"],
                    sum(item["observations"] for item in outcome_metrics.values()),
                ),
            },
            "funnel": funnel_report(
                conn,
                since=f"{start}T00:00:00",
                until=f"{end}T23:59:59.999999+00:00",
            ),
            "ai_visibility": visibility.visibility_summary(conn, since=start, until=end),
        },
    }
    return report


def monthly_review(
    conn: sqlite3.Connection, *, period_start: str, period_end: str, now: str | None = None
) -> dict[str, Any]:
    return weekly_review(conn, period_start=period_start, period_end=period_end, kind="monthly", now=now)


def render_review(report: Mapping[str, Any]) -> str:
    """Markdown for a review; each section repeats the formula that produced its numbers."""
    sections = report.get("sections") or {}
    lines = [
        f"# Editorial review ({report.get('kind')}) {report.get('period_start')} → {report.get('period_end')}",
        "",
        f"Generated: {report.get('generated_at')}",
    ]
    topics = sections.get("topics") or {}
    lines.append("")
    lines.append("## Topics")
    for row in topics.get("rows") or []:
        lines.append(f"- {row['topic']}: {row['items']} item(s) ({', '.join(row['content_ids'])})")
    lines.append(f"_Calculation_: {topics.get('calculation', {}).get('formula', '')} (sources: {', '.join(topics.get('calculation', {}).get('sources', []))}, n={topics.get('calculation', {}).get('n')})")
    formats = sections.get("formats") or {}
    lines.append("")
    lines.append("## Formats")
    for row in formats.get("rows") or []:
        lines.append(f"- {row['format']}: {row['items']} item(s)")
    lines.append(f"_Calculation_: {formats.get('calculation', {}).get('formula', '')} (n={formats.get('calculation', {}).get('n')})")
    cost = sections.get("cost") or {}
    lines.append("")
    lines.append("## Cost")
    if cost.get("available"):
        lines.append(f"- Total: ₹{cost.get('total_inr')} across {cost.get('entries')} ledger row(s)")
    else:
        lines.append(f"- Total: not available ({cost.get('missing_reason')})")
    lines.append(f"- Local model runs: {cost.get('local_model_runs')} (cost ₹{cost.get('local_cost_inr')})")
    lines.append(f"_Calculation_: {cost.get('calculation', {}).get('formula', '')}")
    outcomes = sections.get("outcomes") or {}
    lines.append("")
    lines.append("## Outcomes")
    for name, metric in (outcomes.get("metrics") or {}).items():
        lines.append(f"- {name}: {metric.get('total')} {metric.get('unit', '')} over {metric.get('observations')} observation(s)")
    lines.append(f"_Calculation_: {outcomes.get('calculation', {}).get('formula', '')}")
    return "\n".join(lines) + "\n"


def write_review(report: Mapping[str, Any], path: str) -> str:
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_review(report), encoding="utf-8")
    return str(target)


# --------------------------------------------------------------------------- stage 1


def _hydrate_recommendation(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    data["evidence"] = _loads(data.get("evidence_json"), {})
    return data


def _latest_features(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT cf.content_id, cf.topic, cf.format, cf.channel
        FROM content_features cf
        WHERE cf.content_version = (
            SELECT cf2.content_version FROM content_features cf2
            WHERE cf2.content_id = cf.content_id
            ORDER BY CAST(cf2.content_version AS INTEGER) DESC, cf2.content_version DESC
            LIMIT 1
        )
        ORDER BY cf.content_id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def generate_recommendations(
    conn: sqlite3.Connection,
    *,
    period_start: str = "",
    period_end: str = "",
    minimum_n: int | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Stage-1 rule-based recommendations; small samples are withheld, not guessed."""
    floor_n = cohorts.MIN_COHORT_N if minimum_n is None else max(1, int(minimum_n))
    stamp = now or utc_now()
    features = _latest_features(conn)
    totals = cohorts._item_totals(conn, "impressions", day_from=period_start, day_to=period_end)
    candidates: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []

    # Rule 1 — a format whose median impressions sit below its channel's median.
    channels: dict[str, dict[str, list[str]]] = {}
    for row in features:
        channel = str(row.get("channel") or "")
        shape = str(row.get("format") or "")
        if not channel or not shape:
            continue
        channels.setdefault(channel, {}).setdefault(shape, []).append(str(row["content_id"]))
    for channel, by_format in sorted(channels.items()):
        all_values = [
            totals[item]["value"]
            for members in by_format.values()
            for item in members
            if item in totals
        ]
        if len(all_values) < floor_n:
            withheld.append(
                {"rule_key": "format_below_channel_median", "subject": channel, "n": len(all_values), "minimum_n": floor_n}
            )
            continue
        channel_median = cohorts.median(all_values)
        for shape, members in sorted(by_format.items()):
            values = [totals[item]["value"] for item in members if item in totals]
            if len(values) < floor_n:
                withheld.append(
                    {
                        "rule_key": "format_below_channel_median",
                        "subject": f"{channel}/{shape}",
                        "n": len(values),
                        "minimum_n": floor_n,
                    }
                )
                continue
            shape_median = cohorts.median(values)
            if shape_median is not None and channel_median is not None and shape_median < channel_median:
                candidates.append(
                    {
                        "rule_key": "format_below_channel_median",
                        "subject_type": "format",
                        "subject_key": f"{channel}/{shape}",
                        "explanation": (
                            f"In {channel}, format '{shape}' has median impressions {shape_median} "
                            f"against a channel median of {channel_median} (n={len(values)}, "
                            f"minimum {floor_n}); shift effort toward formats that beat the channel median."
                        ),
                        "evidence": {
                            "channel": channel,
                            "format": shape,
                            "format_median": shape_median,
                            "channel_median": channel_median,
                            "n": len(values),
                            "minimum_n": floor_n,
                            "formula": "median of per-item SUM(impressions) in window, per format vs whole channel",
                        },
                        "sample_size": len(values),
                        "metric": "impressions",
                        "metric_value": shape_median,
                    }
                )

    # Rule 2 — a topic whose per-item mean impressions rank in the top quartile.
    topics: dict[str, list[str]] = {}
    for row in features:
        topic = str(row.get("topic") or "").strip()
        if topic:
            topics.setdefault(topic, []).append(str(row["content_id"]))
    measured_all = [totals[item]["value"] for item in totals]
    for topic, members in sorted(topics.items()):
        values = [totals[item]["value"] for item in members if item in totals]
        if len(values) < floor_n:
            withheld.append(
                {"rule_key": "promote_topic", "subject": topic, "n": len(values), "minimum_n": floor_n}
            )
            continue
        topic_mean = sum(values) / len(values)
        pct = cohorts.percentile_rank(measured_all, topic_mean)
        if pct is not None and pct >= 75.0:
            candidates.append(
                {
                    "rule_key": "promote_topic",
                    "subject_type": "topic",
                    "subject_key": topic,
                    "explanation": (
                        f"Topic '{topic}' averages {round(topic_mean, 2)} impressions per item, "
                        f"at the {round(pct, 1)}th percentile across measured items (n={len(values)}, "
                        f"minimum {floor_n}); consider planning a follow-up."
                    ),
                    "evidence": {
                        "topic": topic,
                        "topic_mean_impressions": round(topic_mean, 4),
                        "percentile": pct,
                        "n": len(values),
                        "minimum_n": floor_n,
                        "formula": "mean of per-item SUM(impressions); midrank percentile across measured items",
                    },
                    "sample_size": len(values),
                    "metric": "impressions",
                    "metric_value": round(topic_mean, 4),
                }
            )

    # Rule 3 — a channel with content but no recorded measurement in the window.
    for channel, by_format in sorted(channels.items()):
        members = [item for group in by_format.values() for item in group]
        measured = [item for item in members if item in totals]
        if len(members) >= floor_n and not measured:
            candidates.append(
                {
                    "rule_key": "collect_channel_measurement",
                    "subject_type": "channel",
                    "subject_key": channel,
                    "explanation": (
                        f"Channel '{channel}' has {len(members)} content item(s) but no recorded "
                        f"impressions in the period; record the channel's analytics before drawing conclusions."
                    ),
                    "evidence": {
                        "channel": channel,
                        "content_items": len(members),
                        "measured_items": 0,
                        "minimum_n": floor_n,
                        "formula": "content_features items in channel vs analytics_observations with metric=impressions",
                    },
                    "sample_size": len(members),
                    "metric": "impressions",
                    "metric_value": None,
                }
            )

    created = 0
    stored: list[dict[str, Any]] = []
    for item in candidates:
        start = str(period_start or "")
        end = str(period_end or "")
        ident = deterministic_id("rec", item["rule_key"], item["subject_key"], start, end)
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO analytics_recommendations (
                recommendation_id, rule_key, subject_type, subject_key, period_start, period_end,
                explanation, evidence_json, sample_size, metric, metric_value, status,
                decided_by, decided_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', '', '', ?)
            """,
            (
                ident,
                item["rule_key"],
                item["subject_type"],
                item["subject_key"],
                start,
                end,
                item["explanation"],
                json.dumps(item["evidence"], sort_keys=True, ensure_ascii=False, default=str),
                int(item["sample_size"]),
                item["metric"],
                item["metric_value"],
                stamp,
            ),
        )
        if cursor.rowcount:
            created += 1
        row = conn.execute(
            "SELECT * FROM analytics_recommendations WHERE recommendation_id = ?", (ident,)
        ).fetchone()
        stored.append(_hydrate_recommendation(row))
    conn.commit()
    return {
        "recommendations": stored,
        "created": created,
        "withheld": withheld,
        "minimum_n": floor_n,
        "period": {"start": period_start, "end": period_end},
        "advisory_only": True,
    }


def list_recommendations(
    conn: sqlite3.Connection, *, status: str = "", rule_key: str = ""
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if status:
        if status not in ("open", "accepted", "dismissed"):
            raise ReviewError("bad_status", "status must be open, accepted or dismissed")
        clauses.append("status = ?")
        params.append(status)
    if rule_key:
        clauses.append("rule_key = ?")
        params.append(str(rule_key))
    rows = conn.execute(
        f"SELECT * FROM analytics_recommendations WHERE {' AND '.join(clauses)} "
        "ORDER BY rule_key, subject_key, recommendation_id",
        tuple(params),
    ).fetchall()
    return [_hydrate_recommendation(row) for row in rows]


def decide_recommendation(
    conn: sqlite3.Connection,
    recommendation_id: str,
    *,
    decision: str,
    actor: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Record the owner's decision on an open recommendation; advisory only."""
    choice = str(decision or "").strip().lower()
    if choice not in DECISIONS:
        raise ReviewError("bad_decision", f"decision must be one of {DECISIONS}")
    who = str(actor or "").strip()
    if not who:
        raise ReviewError("actor_required", "a decision needs to record who made it")
    row = conn.execute(
        "SELECT * FROM analytics_recommendations WHERE recommendation_id = ?",
        (str(recommendation_id or ""),),
    ).fetchone()
    if row is None:
        raise ReviewError("unknown_recommendation", f"no recommendation {recommendation_id!r}")
    current = _hydrate_recommendation(row)
    if current["status"] != "open":
        raise ReviewError(
            "already_decided",
            f"recommendation {recommendation_id} is already {current['status']}",
        )
    conn.execute(
        "UPDATE analytics_recommendations SET status = ?, decided_by = ?, decided_at = ? "
        "WHERE recommendation_id = ?",
        (choice, who, now or utc_now(), str(recommendation_id)),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM analytics_recommendations WHERE recommendation_id = ?",
        (str(recommendation_id),),
    ).fetchone()
    return _hydrate_recommendation(row)


def metric_definition_audit(conn: sqlite3.Connection) -> dict[str, Any]:
    """FR-067 audit: every metric has a complete definition and none is a universal AI score."""
    return cohorts.definition_audit(conn)
