"""Phase 7 performance comparisons with the minimum-n gate (MB7-03).

Answers "which campaign / format / pillar performed better on <metric>" from stored
observations only, and refuses to answer when the sample cannot support the claim. It reuses the
same gate as the legacy editorial reports (:func:`lexbrief.analytics.reports.gate`): enough rows
(``minimum_n``), at least two distinct pieces, and at least one row the platform stated rather
than a person typing. A group that fails the gate is kept in ``withheld`` with its numbers and
the reason beside it, never silently dropped.

Attribution is read from the database, never from a function argument:

* **format** — the stored script envelope (``content_versions.what_happened`` JSON ``format`` or
  the ``formats-v1:<format>`` prompt version), falling back to an unambiguous content kind.
* **campaign** — the script envelope's ``generated_from.campaign_id``, then a campaign's own
  ``detail_json`` content refs, then an approval's frozen content list.
* **pillar** — the attributed campaign's ``pillar_slug``, shown with the brand pillar name.

A row with no link ends up in the ``unattributed`` group, which is reported but never recommended.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.analytics import reports as analytics_reports
from lexbrief.analytics import store as analytics_store
from lexbrief.studio import experiments as experiments_store
from lexbrief.studio.formats import FORMATS, FORMAT_LABELS

__all__ = [
    "DIMENSIONS",
    "DIMENSION_LABELS",
    "PerformanceError",
    "attribute_rows",
    "compare",
    "overview",
]

DIMENSIONS: tuple[str, ...] = ("campaign", "format", "pillar")

DIMENSION_LABELS: dict[str, str] = {
    "campaign": "Campaign",
    "format": "Content format",
    "pillar": "Editorial pillar",
}

DEFAULT_MINIMUM_N = analytics_reports.DEFAULT_MINIMUM_N
_UNATTRIBUTED = "unattributed"

#: Content kinds whose name maps to exactly one format; ambiguous kinds (video_script,
#: social_thread) are only attributed from the stored script envelope.
_KIND_FORMATS: dict[str, str] = {
    "explainer": "website_article",
    "newsletter": "newsletter_draft",
}


class PerformanceError(ValueError):
    """A comparison request that cannot be answered as asked. Carries a stable code."""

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


def _field_error(field: str, message: str) -> PerformanceError:
    return PerformanceError(message, code="validation", errors=[{"field": field, "message": message}])


def _loads(text: object, fallback: Any) -> Any:
    try:
        return json.loads(str(text or ""))
    except ValueError:
        return fallback


def _chunks(values: Sequence[str], size: int = 400) -> list[tuple[str, ...]]:
    return [tuple(values[start : start + size]) for start in range(0, len(values), size)]


# -- attribution --------------------------------------------------------------


def _pillar_names(conn: sqlite3.Connection) -> dict[str, str]:
    names: dict[str, str] = {
        "law-public-policy": "Law and public policy",
        "ai-technology": "AI and technology",
        "business-finance": "Business and finance",
        "automobiles-mobility": "Automobiles and mobility",
    }
    try:
        for row in conn.execute("SELECT slug, name FROM brand_pillars").fetchall():
            if row and row[0]:
                names[str(row[0])] = str(row[1] or row[0])
    except sqlite3.Error:
        pass
    return names


def _format_from_version(prompt_version: object, what_happened: object) -> str:
    envelope = _loads(what_happened, {})
    if isinstance(envelope, dict):
        fmt = str(envelope.get("format") or "").strip().lower()
        if fmt in FORMATS:
            return fmt
    prompt = str(prompt_version or "").strip()
    if ":" in prompt:
        candidate = prompt.rsplit(":", 1)[-1].strip().lower()
        if candidate in FORMATS:
            return candidate
    return ""


def _campaign_from_envelope(what_happened: object) -> str:
    envelope = _loads(what_happened, {})
    if not isinstance(envelope, dict):
        return ""
    generated = envelope.get("generated_from")
    if isinstance(generated, Mapping):
        campaign_id = str(generated.get("campaign_id") or "").strip()
        if campaign_id:
            return campaign_id
    return str(envelope.get("campaign_id") or "").strip()


def _campaign_refs_from_detail(detail_json: object) -> list[str]:
    detail = _loads(detail_json, {})
    if not isinstance(detail, dict):
        return []
    found: list[str] = []
    refs = detail.get("content_refs")
    if isinstance(refs, list):
        for ref in refs:
            if isinstance(ref, Mapping) and str(ref.get("item_id") or "").strip():
                found.append(str(ref["item_id"]).strip())
    ids = detail.get("item_ids")
    if isinstance(ids, list):
        for item_id in ids:
            if str(item_id or "").strip():
                found.append(str(item_id).strip())
    return found


def _campaign_from_approvals(conn: sqlite3.Connection) -> dict[str, str]:
    """item_id → campaign_id from frozen approvals, newest first (first hit wins)."""
    mapping: dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT campaign_id, frozen_json FROM campaign_approvals"
            " ORDER BY approved_at DESC, rowid DESC"
        ).fetchall()
    except sqlite3.Error:
        return mapping
    for row in rows:
        campaign_id = str(row["campaign_id"] or "").strip()
        frozen = _loads(row["frozen_json"], {})
        if not campaign_id or not isinstance(frozen, dict):
            continue
        content = frozen.get("content")
        if not isinstance(content, list):
            continue
        for entry in content:
            if not isinstance(entry, Mapping):
                continue
            item_id = str(entry.get("item_id") or "").strip()
            if item_id and item_id not in mapping:
                mapping[item_id] = campaign_id
    return mapping


def _campaign_info(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    info: dict[str, dict[str, str]] = {}
    try:
        rows = conn.execute(
            "SELECT campaign_id, title, pillar_slug FROM campaigns"
        ).fetchall()
    except sqlite3.Error:
        return info
    for row in rows:
        campaign_id = str(row["campaign_id"] or "")
        if campaign_id:
            info[campaign_id] = {
                "title": str(row["title"] or campaign_id),
                "pillar_slug": str(row["pillar_slug"] or ""),
            }
    return info


def _campaign_from_campaign_rows(conn: sqlite3.Connection) -> dict[str, str]:
    mapping: dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT campaign_id, detail_json FROM campaigns ORDER BY created_at DESC, rowid DESC"
        ).fetchall()
    except sqlite3.Error:
        return mapping
    for row in rows:
        campaign_id = str(row["campaign_id"] or "").strip()
        if not campaign_id:
            continue
        for item_id in _campaign_refs_from_detail(row["detail_json"]):
            if item_id not in mapping:
                mapping[item_id] = campaign_id
    return mapping


def _item_meta(conn: sqlite3.Connection, item_ids: set[str]) -> dict[str, dict[str, str]]:
    """Read the stored format and campaign link for each content item."""
    wanted = sorted(item_id for item_id in item_ids if item_id)
    if not wanted:
        return {}
    items: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(wanted):
        placeholders = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT item_id, kind, current_version FROM content_items"
            f" WHERE item_id IN ({placeholders})",
            chunk,
        ).fetchall():
            items[str(row["item_id"])] = {
                "kind": str(row["kind"] or ""),
                "current_version": int(row["current_version"] or 0),
            }
    if not items:
        return {}

    # Latest stored version per item: the pinned current version when present, else the highest.
    versions: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(sorted(items)):
        placeholders = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT item_id, version, prompt_version, what_happened FROM content_versions"
            f" WHERE item_id IN ({placeholders}) ORDER BY version DESC",
            chunk,
        ).fetchall():
            item_id = str(row["item_id"])
            current = items[item_id]["current_version"]
            if current and int(row["version"]) != current:
                continue
            versions.setdefault(
                item_id,
                {
                    "prompt_version": row["prompt_version"],
                    "what_happened": row["what_happened"],
                },
            )
    campaign_fallback = _campaign_from_campaign_rows(conn)
    approval_fallback = _campaign_from_approvals(conn)
    meta: dict[str, dict[str, str]] = {}
    for item_id, info in items.items():
        version = versions.get(item_id) or {}
        fmt = _format_from_version(
            version.get("prompt_version", ""), version.get("what_happened", "")
        )
        if not fmt:
            fmt = _KIND_FORMATS.get(info["kind"], "")
        campaign_id = _campaign_from_envelope(version.get("what_happened", ""))
        if not campaign_id:
            campaign_id = campaign_fallback.get(item_id) or approval_fallback.get(item_id, "")
        meta[item_id] = {"format": fmt, "campaign_id": campaign_id}
    return meta


def attribute_rows(
    conn: sqlite3.Connection,
    rows: Sequence[Mapping[str, Any]],
    dimension: str,
) -> list[dict[str, Any]]:
    """Attach ``group_key`` and ``group_label`` to each observation for one dimension."""
    dim = str(dimension or "").strip().lower()
    if dim not in DIMENSIONS:
        raise _field_error("dimension", f"dimension must be one of {', '.join(DIMENSIONS)}")
    item_ids = {str(row.get("item_id") or "") for row in rows if row.get("item_id")}
    meta = _item_meta(conn, item_ids)
    campaigns = _campaign_info(conn)
    pillars = _pillar_names(conn)
    out: list[dict[str, Any]] = []
    for row in rows:
        item_id = str(row.get("item_id") or "")
        info = meta.get(item_id) or {}
        key = _UNATTRIBUTED
        label = "Unattributed"
        attributed = False
        if dim == "format":
            fmt = info.get("format", "")
            if fmt:
                key, label, attributed = fmt, FORMAT_LABELS.get(fmt, fmt), True
        elif dim == "campaign":
            campaign_id = info.get("campaign_id", "")
            if campaign_id:
                key = campaign_id
                label = campaigns.get(campaign_id, {}).get("title") or campaign_id
                attributed = True
        else:  # pillar
            campaign_id = info.get("campaign_id", "")
            pillar_slug = campaigns.get(campaign_id, {}).get("pillar_slug", "") if campaign_id else ""
            if pillar_slug:
                key, label, attributed = pillar_slug, pillars.get(pillar_slug, pillar_slug), True
        annotated = dict(row)
        annotated["group_key"] = key
        annotated["group_label"] = label
        annotated["attributed"] = attributed
        out.append(annotated)
    return out


# -- statistics and gate ------------------------------------------------------


def _subject_key(row: Mapping[str, Any]) -> str:
    item_id = str(row.get("item_id") or "")
    if item_id:
        return f"item:{item_id}"
    brief_id = str(row.get("brief_id") or "")
    if brief_id:
        return f"brief:{brief_id}"
    page = str(row.get("page") or "")
    if page:
        return f"page:{page}"
    return f"row:{row.get('observation_id') or ''}"


def _stats(
    rows: Sequence[Mapping[str, Any]], metric: str, *, value_field: str
) -> dict[str, Any]:
    values = [float(row.get("value") or 0.0) for row in rows]
    days = sorted({str(row.get("day") or "") for row in rows if row.get("day")})
    pieces = {_subject_key(row) for row in rows}
    sources = sorted({str(row.get("source") or "") for row in rows if row.get("source")})
    stated = sum(
        1 for row in rows if str(row.get("source") or "") in analytics_reports.PLATFORM_STATED
    )
    total = sum(values)
    mean = total / len(values) if values else 0.0
    return {
        "metric": metric,
        "n": len(rows),
        "sum": round(total, 4),
        "mean": round(mean, 4),
        "low": round(min(values), 4) if values else None,
        "high": round(max(values), 4) if values else None,
        "pieces": len(pieces),
        "days": len(days),
        "first_day": days[0] if days else "",
        "last_day": days[-1] if days else "",
        "sources": sources,
        "stated": stated,
        "mixed_sources": len(sources) > 1,
        "value": round(total if value_field == "sum" else mean, 4),
        "observation_ids": [
            str(row.get("observation_id") or "") for row in rows if row.get("observation_id")
        ][:50],
    }


def _default_value_field(metric: str, override: str = "") -> str:
    if override:
        choice = str(override).strip().lower()
        if choice not in ("sum", "mean"):
            raise _field_error("value_field", "value_field must be 'sum' or 'mean'")
        return choice
    spec = analytics_store.METRICS.get(metric) or {}
    return "sum" if str(spec.get("unit") or "") == "count" else "mean"


def compare(
    conn: sqlite3.Connection,
    metric: str,
    *,
    dimension: str = "format",
    platform: str = "",
    source: str = "",
    day_from: str = "",
    day_to: str = "",
    minimum_n: int = DEFAULT_MINIMUM_N,
    value_field: str = "",
) -> dict[str, Any]:
    """Rank attributed groups on one stored metric, gating each group before it may be cited."""
    dim = str(dimension or "").strip().lower()
    if dim not in DIMENSIONS:
        raise _field_error("dimension", f"dimension must be one of {', '.join(DIMENSIONS)}")
    name = str(metric or "").strip().lower()
    if not name:
        raise _field_error("metric", "a metric is required for a comparison")
    try:
        analytics_store.require_metric(name)
    except analytics_store.AnalyticsError as exc:
        raise _field_error("metric", str(exc)) from None
    try:
        floor = int(minimum_n)
    except (TypeError, ValueError):
        raise _field_error("minimum_n", "minimum_n must be a whole number of at least 1") from None
    if isinstance(minimum_n, bool) or floor < 1:
        raise _field_error("minimum_n", "minimum_n must be a whole number of at least 1")
    spec = analytics_store.METRICS[name]
    field = _default_value_field(name, value_field)
    better = str(spec.get("better") or "higher")
    worst_first = better == "lower"

    try:
        rows = analytics_store.values_for(
            conn,
            name,
            platform=platform,
            source=source,
            day_from=day_from,
            day_to=day_to,
            item_only=False,
            totals_only=True,
        )
    except analytics_store.AnalyticsError as exc:
        raise PerformanceError(str(exc), code="validation") from None
    annotated = attribute_rows(conn, rows, dim)

    grouped: dict[str, list[dict[str, Any]]] = {}
    labels: dict[str, str] = {}
    attributed_flags: dict[str, bool] = {}
    for row in annotated:
        key = str(row["group_key"])
        grouped.setdefault(key, []).append(row)
        labels[key] = str(row["group_label"])
        attributed_flags[key] = attributed_flags.get(key, True) and bool(row.get("attributed"))
    if _UNATTRIBUTED in labels:
        labels[_UNATTRIBUTED] = "Unattributed (no campaign/format/pillar link)"
        attributed_flags[_UNATTRIBUTED] = False

    entries: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    for key, group_rows in grouped.items():
        stats = _stats(group_rows, name, value_field=field)
        stats["key"] = key
        stats["label"] = labels.get(key, key)
        stats["attributed"] = bool(attributed_flags.get(key, False))
        stats["unit"] = str(spec.get("unit") or "")
        stats["better"] = better
        stats["aggregation"] = field
        reason = analytics_reports.gate(
            stats,
            subject=stats["label"],
            metric=name,
            unit_field="pieces",
            unit_word="distinct pieces",
            minimum_n=floor,
        )
        if reason:
            stats["reason"] = reason
            withheld.append(stats)
        else:
            entries.append(stats)

    entries.sort(key=lambda item: float(item.get("value") or 0.0), reverse=not worst_first)
    withheld.sort(key=lambda item: (-int(item.get("n") or 0), str(item.get("label") or "")))
    for index, entry in enumerate(entries, start=1):
        entry["rank"] = index

    notes: list[str] = []
    comparisons: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []
    leader = entries[0] if entries else None
    if len(entries) >= 2 and leader is not None:
        leader_value = float(leader.get("value") or 0.0)
        for entry in entries[1:]:
            value = float(entry.get("value") or 0.0)
            difference = round(value - leader_value, 4)
            pct = (
                round((value - leader_value) / abs(leader_value) * 100.0, 2)
                if leader_value != 0
                else None
            )
            comparisons.append(
                {
                    "key": entry["key"],
                    "label": entry["label"],
                    "rank": entry["rank"],
                    "value": entry["value"],
                    "leader_key": leader["key"],
                    "leader_label": leader["label"],
                    "leader_value": leader["value"],
                    "difference_from_leader": difference,
                    "pct_from_leader": pct,
                    "direction": "below" if difference < 0 else ("above" if difference > 0 else "equal"),
                }
            )
        eligible = [entry for entry in entries if entry.get("attributed")]
        if len(eligible) >= 2:
            top, runner_up = eligible[0], eligible[1]
            unit_text = str(spec.get("unit") or "")
            aggregation_word = "sum" if field == "sum" else "mean"
            text = (
                f"{top['label']} leads on {name} with a {aggregation_word} of {top['value']} "
                f"{unit_text} over {top['n']} stored row(s) from {top['pieces']} piece(s) "
                f"({top['first_day']} to {top['last_day']}, sources: {', '.join(top['sources'])}), "
                f"against {runner_up['label']} at {runner_up['value']} {unit_text} over "
                f"{runner_up['n']} row(s) from {runner_up['pieces']} piece(s)."
            )
            recommendations.append(
                {
                    "text": text,
                    "metric": name,
                    "dimension": dim,
                    "key": top["key"],
                    "label": top["label"],
                    "value": top["value"],
                    "n": top["n"],
                    "pieces": top["pieces"],
                    "sources": top["sources"],
                    "observation_ids": top["observation_ids"],
                    "versus": {
                        "key": runner_up["key"],
                        "label": runner_up["label"],
                        "value": runner_up["value"],
                        "n": runner_up["n"],
                        "pieces": runner_up["pieces"],
                        "observation_ids": runner_up["observation_ids"],
                    },
                }
            )
        else:
            notes.append(
                "Fewer than two attributed groups passed the gate, so no recommendation names a "
                "winner; unattributed rows are reported but never recommended."
            )
    else:
        notes.append(
            f"{len(entries)} group(s) passed the gate (minimum_n={floor}, at least "
            f"{analytics_reports.MINIMUM_UNITS} distinct pieces, not all manual), so no "
            "comparison or recommendation is made."
        )
    if withheld:
        notes.append(
            f"{len(withheld)} group(s) were withheld by the gate; their numbers and the reason "
            "stay listed beside the entries."
        )

    return {
        "metric": name,
        "unit": str(spec.get("unit") or ""),
        "better": better,
        "better_meaning": analytics_store.BETTER_MEANING.get(better, ""),
        "meaning": str(spec.get("meaning") or ""),
        "dimension": dim,
        "dimension_label": DIMENSION_LABELS.get(dim, dim),
        "value_field": field,
        "aggregation_note": (
            f"{'Sum' if field == 'sum' else 'Mean'} of stored {name} observations, computed here "
            "from analytics_observations rows (per-query slices excluded)."
        ),
        "minimum_n": floor,
        "minimum_units": analytics_reports.MINIMUM_UNITS,
        "filters": {
            "platform": str(platform or ""),
            "source": str(source or ""),
            "day_from": str(day_from or ""),
            "day_to": str(day_to or ""),
        },
        "total_rows": len(rows),
        "considered": len(grouped),
        "entries": entries,
        "withheld": withheld,
        "leader": leader,
        "comparisons": comparisons,
        "recommendations": recommendations,
        "notes": notes,
    }


def overview(
    conn: sqlite3.Connection,
    *,
    metric: str = "",
    dimension: str = "format",
    platform: str = "",
    source: str = "",
    day_from: str = "",
    day_to: str = "",
    minimum_n: int = DEFAULT_MINIMUM_N,
) -> dict[str, Any]:
    """One screen's worth of Phase 7 state: the comparison (if a metric was chosen) and the registry."""
    dim = str(dimension or "format").strip().lower()
    if dim not in DIMENSIONS:
        raise _field_error("dimension", f"dimension must be one of {', '.join(DIMENSIONS)}")
    comparison = None
    if str(metric or "").strip():
        comparison = compare(
            conn,
            metric,
            dimension=dim,
            platform=platform,
            source=source,
            day_from=day_from,
            day_to=day_to,
            minimum_n=minimum_n,
        )
    return {
        "metric": str(metric or "").strip().lower(),
        "dimension": dim,
        "available_metrics": list(analytics_store.metric_names()),
        "dimensions": list(DIMENSIONS),
        "comparison": comparison,
        "experiments": experiments_store.list_experiments(conn),
        "counts": analytics_store.counts(conn),
    }
