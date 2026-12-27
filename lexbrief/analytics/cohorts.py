"""Cohort baselines, visible performance components and metric definitions (spec §14.5–14.6; FR-060, FR-061).

A performance number is only meaningful **within a cohort** — the same channel and the
same format (and, when a window is given, the same time window). This module never lets
raw numbers from two channels be compared: :func:`compare_within_cohort` refuses with
``incomparable_cohorts``.

The score of §14.6 is built from visible components:

    score = w1·ReachPercentile + w2·ConsumptionQuality + w3·SaveShareSignal
            + w4·QualifiedClickSignal + w5·ConversionSignal
            − w6·NegativeFeedbackPenalty

Rules implemented, not just described:

* percentile normalisation **within** the cohort;
* small samples are shrunk toward the 50 baseline: ``(n·p + k·50)/(n + k)``;
* a cohort below ``minimum_n`` is reported as ``insufficient_sample`` with baseline
  ``None`` — never zero;
* a missing measurement stays missing (``available: False`` + ``missing_reason``), it is
  not imputed;
* every component score is returned alongside the total so the weight is auditable;
* weights are versioned and changing them requires owner approval through
  :func:`set_weights`.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.analytics import store
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

#: Minimum items in a cohort before a baseline is published.
MIN_COHORT_N = 5

#: Shrinkage constant k in (n·p + k·50)/(n + k).
SHRINK_K = 5.0

WEIGHTS_VERSION = "1"

#: Positive component weights (sum to 1.0) and the penalty weight — version 1, owner-approved.
WEIGHTS: dict[str, float] = {
    "reach_percentile": 0.30,
    "consumption_quality": 0.25,
    "save_share_signal": 0.15,
    "qualified_click_signal": 0.15,
    "conversion_signal": 0.15,
}

NEGATIVE_WEIGHT = 0.10

#: Which stored metrics feed each component, in preference order.
SIGNAL_METRICS: dict[str, tuple[str, ...]] = {
    "reach_percentile": ("impressions", "views", "reach"),
    "consumption_quality": ("average_view_duration_seconds", "minutes_watched", "views"),
    "save_share_signal": ("saves", "shares", "likes"),
    "qualified_click_signal": ("clicks",),
    "conversion_signal": ("subscribers_gained",),
}

#: §14.5 metric definitions, registered at version 1 by :func:`ensure_metric_definitions`.
DEFAULT_METRIC_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "name": "engagement_rate_by_reach",
        "formula": "sum(interactions) / sum(reach)",
        "numerator": "saves + shares + likes + comments",
        "denominator": "reach",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "save_rate",
        "formula": "saves / reach",
        "numerator": "saves",
        "denominator": "reach",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "share_rate",
        "formula": "shares / reach",
        "numerator": "shares",
        "denominator": "reach",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "qualified_click_rate",
        "formula": "qualified_clicks / impressions",
        "numerator": "qualified_clicks",
        "denominator": "impressions",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "newsletter_conversion",
        "formula": "newsletter_subscriptions / page_views",
        "numerator": "newsletter_subscriptions",
        "denominator": "page_views",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "video_completion_rate",
        "formula": "completed_views / started_views",
        "numerator": "completed_views",
        "denominator": "started_views",
        "unit": "ratio",
        "window_days": 7,
    },
    {
        "name": "publication_success_rate",
        "formula": "verified_published / approved_for_publication",
        "numerator": "verified_published events",
        "denominator": "review_approved events",
        "unit": "ratio",
        "window_days": 30,
    },
    {
        "name": "source_freshness",
        "formula": "median(now - primary_source_published_at)",
        "numerator": "article age in hours at publication",
        "denominator": "items published",
        "unit": "hours",
        "window_days": 30,
    },
    {
        "name": "research_to_publish_latency",
        "formula": "median(verified_published_at - topic_selected_at)",
        "numerator": "elapsed hours from topic_selected to verified_published",
        "denominator": "verified published items",
        "unit": "hours",
        "window_days": 30,
    },
    {
        "name": "correction_rate",
        "formula": "publication_corrected / verified_published",
        "numerator": "publication_corrected events",
        "denominator": "verified_published events",
        "unit": "ratio",
        "window_days": 30,
    },
)

FEATURE_COLUMNS: tuple[str, ...] = (
    "topic",
    "subtopic",
    "pillar",
    "series",
    "category",
    "freshness_hours",
    "source_count",
    "primary_source_strength",
    "novelty",
    "significance",
    "audience_segment",
    "user_task",
    "angle",
    "hook_type",
    "format",
    "length_bucket",
    "media_type",
    "visual_style",
    "cta_type",
    "channel",
    "published_day",
    "published_hour",
    "research_complexity",
    "human_review_level",
    "production_cost_inr",
    "risk_category",
    "prompt_version",
    "model_version",
)

NUMERIC_FEATURES = frozenset(
    {
        "freshness_hours",
        "source_count",
        "primary_source_strength",
        "novelty",
        "significance",
        "published_hour",
        "production_cost_inr",
    }
)

TEXT_FEATURES = frozenset(FEATURE_COLUMNS) - NUMERIC_FEATURES


class CohortError(store.AnalyticsError):
    """A cohort operation was refused; ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _loads(text: Any, fallback: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not isinstance(text, str) or not text:
        return fallback
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return fallback


# --------------------------------------------------------------------------- percentile


def percentile_rank(values: Sequence[float], value: float) -> float | None:
    """Midrank percentile (0–100): share of values below plus half the ties."""
    numbers = [float(item) for item in values]
    if not numbers:
        return None
    target = float(value)
    below = sum(1 for item in numbers if item < target)
    equal = sum(1 for item in numbers if item == target)
    return round((below + 0.5 * equal) / len(numbers) * 100.0, 4)


def median(values: Sequence[float]) -> float | None:
    numbers = sorted(float(item) for item in values)
    if not numbers:
        return None
    middle = len(numbers) // 2
    if len(numbers) % 2:
        return numbers[middle]
    return (numbers[middle - 1] + numbers[middle]) / 2.0


def shrink(percentile: float, n: int, *, k: float = SHRINK_K) -> float:
    """Small-sample shrinkage toward the 50 baseline."""
    return round((float(n) * float(percentile) + k * 50.0) / (float(n) + k), 4)


# ------------------------------------------------------------------ metric definitions


def _hydrate_definition(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    return dict(row)


def register_metric_definition(
    conn: sqlite3.Connection,
    *,
    name: str,
    formula: str,
    numerator: str,
    denominator: str,
    unit: str = "",
    platform: str = "*",
    window_days: int = 0,
    notes: str = "",
    version: int | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Register one versioned definition; re-registering the same version is a no-op."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise CohortError("name_required", "a metric definition needs a name")
    if not str(formula or "").strip() or not str(numerator or "").strip() or not str(denominator or "").strip():
        raise CohortError(
            "definition_incomplete",
            "a metric definition needs formula, numerator and denominator",
        )
    clean_platform = str(platform or "*").strip() or "*"
    if version is None:
        row = conn.execute(
            "SELECT MAX(version) AS top FROM metric_definitions WHERE name = ? AND platform = ?",
            (clean_name, clean_platform),
        ).fetchone()
        top = int(row["top"] or 0) if row is not None else 0
        version = top + 1
    number = int(version)
    if number < 1:
        raise CohortError("bad_version", "definition version must be >= 1")
    ident = deterministic_id("mdf", clean_name, clean_platform, number)
    existing = conn.execute(
        "SELECT * FROM metric_definitions WHERE definition_id = ?", (ident,)
    ).fetchone()
    if existing is not None:
        data = _hydrate_definition(existing)
        data["created"] = False
        return data
    conn.execute(
        """
        INSERT INTO metric_definitions (
            definition_id, name, platform, version, formula, numerator, denominator,
            unit, window_days, notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ident,
            clean_name,
            clean_platform,
            number,
            str(formula).strip(),
            str(numerator).strip(),
            str(denominator).strip(),
            str(unit or "").strip(),
            max(0, int(window_days or 0)),
            str(notes or "").strip(),
            now or utc_now(),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM metric_definitions WHERE definition_id = ?", (ident,)).fetchone()
    data = _hydrate_definition(row)
    data["created"] = True
    return data


def ensure_metric_definitions(conn: sqlite3.Connection, *, now: str | None = None) -> list[dict[str, Any]]:
    """Register every §14.5 definition at version 1 if not already present."""
    results = []
    for item in DEFAULT_METRIC_DEFINITIONS:
        results.append(
            register_metric_definition(
                conn,
                name=item["name"],
                formula=item["formula"],
                numerator=item["numerator"],
                denominator=item["denominator"],
                unit=item["unit"],
                window_days=item["window_days"],
                version=1,
                now=now,
            )
        )
    return results


def list_metric_definitions(conn: sqlite3.Connection, *, name: str = "") -> list[dict[str, Any]]:
    if name:
        rows = conn.execute(
            "SELECT * FROM metric_definitions WHERE name = ? ORDER BY platform, version",
            (str(name).strip(),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM metric_definitions ORDER BY name, platform, version"
        ).fetchall()
    return [_hydrate_definition(row) for row in rows]


def definition_audit(conn: sqlite3.Connection) -> dict[str, Any]:
    """FR-067 / §14.5: every metric has a formula, numerator, denominator and version."""
    definitions = list_metric_definitions(conn)
    incomplete = []
    forbidden_scores = []
    for item in definitions:
        if not (
            str(item.get("formula") or "").strip()
            and str(item.get("numerator") or "").strip()
            and str(item.get("denominator") or "").strip()
            and int(item.get("version") or 0) >= 1
        ):
            incomplete.append(item.get("name"))
        lowered = str(item.get("name") or "").lower()
        if "universal" in lowered or "visibility_score" in lowered or "overall_ai" in lowered:
            forbidden_scores.append(item.get("name"))
    covered = {str(item.get("name")) for item in definitions}
    expected = sorted({str(item["name"]) for item in DEFAULT_METRIC_DEFINITIONS})
    uncovered = sorted(name for name in expected if name not in covered)
    return {
        "definitions": len(definitions),
        "incomplete": sorted(set(incomplete)),
        "uncovered_required_definitions": uncovered,
        "store_metrics_covered_by_store": len(list(store.metric_names())),
        "universal_scores": sorted(set(forbidden_scores)),
        "passed": bool(definitions) and not incomplete and not uncovered and not forbidden_scores,
    }


def set_weights(
    conn: sqlite3.Connection,
    weights: Mapping[str, float],
    *,
    version: str,
    actor: str,
    now: str | None = None,
) -> dict[str, Any]:
    """Versioned weights in ``meta``; only the owner may change them (FR-065)."""
    if str(actor or "").strip().lower() != "owner":
        raise CohortError("owner_approval_required", "changing score weights requires owner approval")
    clean = {key: float(value) for key, value in weights.items()}
    if set(clean) != set(WEIGHTS):
        raise CohortError("bad_weights", f"weights must name exactly {sorted(WEIGHTS)}")
    if any(value < 0 for value in clean.values()) or abs(sum(clean.values()) - 1.0) > 1e-6:
        raise CohortError("bad_weights", "weights must be non-negative and sum to 1.0")
    stamp = now or utc_now()
    record = {"version": str(version), "weights": clean, "approved_by": "owner", "approved_at": stamp}
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (f"analytics_weights:{version}", _dumps(record)),
    )
    conn.commit()
    return record


# ------------------------------------------------------------------ content features


def _hydrate_features(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    return dict(row)


def upsert_content_features(
    conn: sqlite3.Connection,
    content_id: str,
    *,
    content_version: str = "1",
    now: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Store (or update) the §14.4 feature row for one content version."""
    key = str(content_id or "").strip()
    version = str(content_version or "1").strip() or "1"
    if not key:
        raise CohortError("content_id_required", "content features need a content_id")
    unknown = [name for name in fields if name not in FEATURE_COLUMNS]
    if unknown:
        raise CohortError("unknown_feature", f"unknown feature column(s): {sorted(unknown)}")
    stamp = now or utc_now()
    ident = deterministic_id("ftr", key, version)
    existing = conn.execute("SELECT * FROM content_features WHERE feature_id = ?", (ident,)).fetchone()
    if existing is None:
        columns = ["feature_id", "content_id", "content_version", "created_at", "updated_at"]
        values: list[Any] = [ident, key, version, stamp, stamp]
        for column in FEATURE_COLUMNS:
            if column in fields:
                columns.append(column)
                values.append(fields[column])
        conn.execute(
            f"INSERT INTO content_features ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            tuple(values),
        )
    else:
        if fields:
            assignments = ", ".join(f"{column} = ?" for column in fields)
            params = list(fields.values()) + [stamp, ident]
            conn.execute(
                f"UPDATE content_features SET {assignments}, updated_at = ? WHERE feature_id = ?",
                tuple(params),
            )
    if fields.get("channel") or fields.get("format"):
        conn.commit()
    else:
        conn.commit()
    row = conn.execute("SELECT * FROM content_features WHERE feature_id = ?", (ident,)).fetchone()
    data = _hydrate_features(row)
    data["created"] = existing is None
    return data


def get_content_features(
    conn: sqlite3.Connection, content_id: str, content_version: str = ""
) -> dict[str, Any] | None:
    key = str(content_id or "").strip()
    if not key:
        return None
    if content_version:
        row = conn.execute(
            "SELECT * FROM content_features WHERE content_id = ? AND content_version = ?",
            (key, str(content_version)),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM content_features WHERE content_id = ? "
            "ORDER BY CAST(content_version AS INTEGER) DESC, content_version DESC LIMIT 1",
            (key,),
        ).fetchone()
    return _hydrate_features(row) if row is not None else None


# ------------------------------------------------------------------- cohort baselines


def _item_totals(
    conn: sqlite3.Connection,
    metric: str,
    *,
    platform: str = "",
    day_from: str = "",
    day_to: str = "",
) -> dict[str, dict[str, Any]]:
    name = store.require_metric(metric)
    clauses = ["metric = ?", "item_id <> ''"]
    params: list[Any] = [name]
    if platform:
        clauses.append("platform = ?")
        params.append(store.require_platform(platform))
    if day_from:
        clauses.append("day >= ?")
        params.append(store.require_day(day_from))
    if day_to:
        clauses.append("day <= ?")
        params.append(store.require_day(day_to))
    rows = conn.execute(
        "SELECT item_id, SUM(value) AS total, COUNT(*) AS observations "
        f"FROM analytics_observations WHERE {' AND '.join(clauses)} GROUP BY item_id",
        tuple(params),
    ).fetchall()
    return {
        str(row["item_id"]): {"value": float(row["total"] or 0.0), "observations": int(row["observations"] or 0)}
        for row in rows
    }


def cohort_members(conn: sqlite3.Connection, *, channel: str, format: str) -> list[str]:
    place = str(channel or "").strip()
    shape = str(format or "").strip()
    if not place or not shape:
        raise CohortError("cohort_required", "a cohort is defined by channel and format")
    rows = conn.execute(
        "SELECT DISTINCT content_id FROM content_features WHERE channel = ? AND format = ? "
        "ORDER BY content_id",
        (place, shape),
    ).fetchall()
    return [str(row["content_id"]) for row in rows]


def cohort_baselines(
    conn: sqlite3.Connection,
    *,
    channel: str,
    format: str,
    metric: str = "impressions",
    platform: str = "",
    minimum_n: int = MIN_COHORT_N,
    day_from: str = "",
    day_to: str = "",
) -> dict[str, Any]:
    """Distribution of one metric across the items of one channel+format cohort."""
    place = str(channel or "").strip()
    shape = str(format or "").strip()
    if not place or not shape:
        raise CohortError("cohort_required", "a cohort is defined by channel and format")
    floor_n = max(1, int(minimum_n))
    members = cohort_members(conn, channel=place, format=shape)
    totals = _item_totals(conn, metric, platform=platform, day_from=day_from, day_to=day_to)
    values = [
        {"content_id": member, "value": totals[member]["value"], "observations": totals[member]["observations"]}
        for member in members
        if member in totals
    ]
    n = len(values)
    numbers = [item["value"] for item in values]
    base: dict[str, Any] = {
        "cohort": {"channel": place, "format": shape},
        "metric": store.require_metric(metric),
        "platform": platform,
        "minimum_n": floor_n,
        "n": n,
        "members": len(members),
        "values": values,
        "window": {"from": day_from, "to": day_to},
    }
    if n < floor_n:
        base.update(
            {
                "available": False,
                "reason": "insufficient_sample",
                "baseline": None,
            }
        )
        return base
    base.update(
        {
            "available": True,
            "reason": "",
            "baseline": {
                "p25": percentile_rank(numbers, 25.0),
                "p50": median(numbers),
                "p75": percentile_rank(numbers, 75.0),
                "mean": round(sum(numbers) / n, 4),
            },
        }
    )
    return base


# ------------------------------------------------------------------ performance score


def score_content(
    conn: sqlite3.Connection,
    content_id: str,
    *,
    minimum_n: int = MIN_COHORT_N,
    platform: str = "",
    day_from: str = "",
    day_to: str = "",
    weights_version: str = WEIGHTS_VERSION,
) -> dict[str, Any]:
    """§14.6 score with every component visible; missing measurements stay missing."""
    key = str(content_id or "").strip()
    features = get_content_features(conn, key)
    if features is None:
        raise CohortError("missing_features", f"no content_features row for {key!r}")
    channel = str(features.get("channel") or "")
    shape = str(features.get("format") or "")
    if not channel or not shape:
        raise CohortError(
            "cohort_required",
            f"content {key!r} has no channel/format; it cannot be placed in a cohort",
        )
    floor_n = max(1, int(minimum_n))
    members = cohort_members(conn, channel=channel, format=shape)
    totals_cache: dict[str, dict[str, dict[str, Any]]] = {}

    def totals_for(metric: str) -> dict[str, dict[str, Any]]:
        if metric not in totals_cache:
            totals_cache[metric] = _item_totals(
                conn, metric, platform=platform, day_from=day_from, day_to=day_to
            )
        return totals_cache[metric]

    components: dict[str, dict[str, Any]] = {}
    missing_components: list[str] = []
    used_metrics: dict[str, list[str]] = {}
    for component, candidates in SIGNAL_METRICS.items():
        parts: list[tuple[str, float, float]] = []  # (metric, raw, percentile)
        skip_reason = ""
        cohort_n = 0
        for metric in candidates:
            totals = totals_for(metric)
            values = [totals[member]["value"] for member in members if member in totals]
            if not values or key not in totals:
                continue
            cohort_n = len(values)
            if cohort_n < floor_n:
                skip_reason = "insufficient_sample"
                continue
            pct = percentile_rank(values, totals[key]["value"])
            if pct is None:
                continue
            parts.append((metric, totals[key]["value"], pct))
        if not parts:
            reason = skip_reason or "no_measurement"
            components[component] = {
                "available": False,
                "metric": candidates[0],
                "raw": None,
                "percentile": None,
                "shrunk": None,
                "cohort_n": cohort_n,
                "missing_reason": reason,
            }
            missing_components.append(component)
            continue
        raw_mean = round(sum(part[1] for part in parts) / len(parts), 4)
        pct_mean = round(sum(part[2] for part in parts) / len(parts), 4)
        weight_n = max(part_n for part_n in [cohort_n])
        components[component] = {
            "available": True,
            "metric": parts[0][0],
            "metrics": [part[0] for part in parts],
            "raw": raw_mean,
            "percentile": pct_mean,
            "shrunk": shrink(pct_mean, weight_n),
            "cohort_n": weight_n,
            "missing_reason": "",
        }
        used_metrics[component] = [part[0] for part in parts]

    # Negative feedback: no negative-feedback metric is stored yet, so it stays missing
    # (zero would pretend it was measured).
    negative_component = {
        "available": False,
        "metric": "negative_feedback",
        "raw": None,
        "percentile": None,
        "shrunk": None,
        "cohort_n": 0,
        "missing_reason": "no_measurement",
    }

    positive_weight = 0.0
    weighted = 0.0
    for component, weight in WEIGHTS.items():
        if components[component]["available"]:
            positive_weight += weight
            weighted += weight * float(components[component]["shrunk"])

    score: float | None = None
    score_reason = ""
    if not components["reach_percentile"]["available"]:
        score_reason = "reach_percentile_missing"
    elif positive_weight <= 0:
        score_reason = "no_available_components"
    else:
        numerator = weighted / positive_weight
        if negative_component["available"]:
            numerator -= NEGATIVE_WEIGHT * float(negative_component["shrunk"])
        score = round(max(0.0, min(100.0, numerator)), 2)

    return {
        "content_id": key,
        "channel": channel,
        "format": shape,
        "cohort": {
            "channel": channel,
            "format": shape,
            "members": len(members),
            "minimum_n": floor_n,
        },
        "weights_version": weights_version,
        "weights": dict(WEIGHTS),
        "negative_weight": NEGATIVE_WEIGHT,
        "components": components,
        "negative_feedback_penalty": negative_component,
        "score": score,
        "score_scale": "0-100",
        "score_reason": score_reason,
        "available_weight": round(positive_weight, 4),
        "missing_components": missing_components,
        "formula": "sum(w_i * shrunk_i) / sum(available w_i) - negative_weight * penalty",
        "sources": ["analytics_observations", "content_features"],
    }


def compare_within_cohort(
    conn: sqlite3.Connection,
    content_a: str,
    content_b: str,
    *,
    minimum_n: int = MIN_COHORT_N,
    platform: str = "",
    day_from: str = "",
    day_to: str = "",
) -> dict[str, Any]:
    """Compare two items only when they share channel and format."""
    first = get_content_features(conn, content_a)
    second = get_content_features(conn, content_b)
    if first is None or second is None:
        raise CohortError("missing_features", "both items need content_features rows to compare")
    cohort_a = (str(first.get("channel") or ""), str(first.get("format") or ""))
    cohort_b = (str(second.get("channel") or ""), str(second.get("format") or ""))
    if not cohort_a[0] or not cohort_a[1]:
        raise CohortError("cohort_required", "item A has no channel/format cohort")
    if cohort_a != cohort_b:
        raise CohortError(
            "incomparable_cohorts",
            f"items are in different cohorts: {cohort_a} vs {cohort_b}; "
            "percentile scores are never compared across channels or formats",
        )
    score_a = score_content(
        conn, content_a, minimum_n=minimum_n, platform=platform, day_from=day_from, day_to=day_to
    )
    score_b = score_content(
        conn, content_b, minimum_n=minimum_n, platform=platform, day_from=day_from, day_to=day_to
    )
    delta = (
        round(float(score_a["score"]) - float(score_b["score"]), 2)
        if score_a["score"] is not None and score_b["score"] is not None
        else None
    )
    return {
        "comparable": True,
        "cohort": {"channel": cohort_a[0], "format": cohort_a[1]},
        "a": score_a,
        "b": score_b,
        "delta": delta,
        "note": "same channel and format; percentiles computed within the shared cohort",
    }
