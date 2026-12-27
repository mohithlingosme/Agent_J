"""AI visibility measurement — five separate kinds, never one score (spec §14.9; FR-066, FR-067).

The five measurements are stored and reported separately because they answer different
questions and have different evidence quality:

==================================  ==================================================
kind                                what it measures
==================================  ==================================================
``crawler_request``                 a server-log request from a declared AI crawler
``verified_crawler_identity``       that request's source verified by a recorded method
``synthetic_citation_test``         a controlled prompt test: did the surface cite us?
``ai_referral_visit``               a human visit attributed to an AI surface
``conversion_repeat``               a downstream conversion or repeat visit
==================================  ==================================================

There is deliberately **no** universal "AI visibility score": :func:`visibility_summary`
returns ``combined_score: None`` and :func:`dashboard_labels` gives each kind its own
label so a dashboard cannot quietly add them up.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.analytics import store
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

ATTRIBUTION_STATUSES: tuple[str, ...] = ("verified", "claimed", "unverified", "unknown")

KIND_META: dict[str, dict[str, Any]] = {
    "crawler_request": {
        "label": "Crawler requests (server log)",
        "meaning": "Requests from user agents that declare themselves AI crawlers; unverified until identity is checked.",
        "counts_as_citation": False,
    },
    "verified_crawler_identity": {
        "label": "Verified crawler identity",
        "meaning": "Crawler requests whose origin was verified by a recorded method (reverse DNS, published IP range, signed header).",
        "counts_as_citation": False,
    },
    "synthetic_citation_test": {
        "label": "Synthetic citation tests",
        "meaning": "Controlled prompt tests of an AI surface; each test records prompt, provider, model version, locale, output reference, citations and reproducibility limits.",
        "counts_as_citation": True,
    },
    "ai_referral_visit": {
        "label": "AI-referred human visits",
        "meaning": "Human sessions attributed to an AI surface; attribution is claimed, unverified or verified — never assumed.",
        "counts_as_citation": False,
    },
    "conversion_repeat": {
        "label": "Conversions and repeat visits",
        "meaning": "Conversions or repeat visits from an AI-referred session; a downstream outcome, not a citation.",
        "counts_as_citation": False,
    },
}

KINDS: tuple[str, ...] = tuple(KIND_META)


class VisibilityError(store.AnalyticsError):
    """A visibility measurement was refused; ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _text(value: object, limit: int = 400) -> str:
    return str(value or "").strip()[:limit]


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else [], sort_keys=True, ensure_ascii=False, default=str)


def _hydrate(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    raw = data.pop("citations_json", "[]")
    try:
        loaded = json.loads(raw) if isinstance(raw, str) and raw else []
    except json.JSONDecodeError:
        loaded = []
    data["citations"] = loaded if isinstance(loaded, list) else []
    data["citations_json"] = raw
    detail_raw = data.pop("detail_json", "{}")
    try:
        detail = json.loads(detail_raw) if isinstance(detail_raw, str) and detail_raw else {}
    except json.JSONDecodeError:
        detail = {}
    data["detail"] = detail if isinstance(detail, Mapping) else {}
    data["detail_json"] = detail_raw
    data["converted"] = bool(data.get("converted"))
    return data


def record_visibility_event(
    conn: sqlite3.Connection,
    kind: str,
    *,
    occurred_at: str = "",
    surface: str = "",
    provider: str = "",
    model_version: str = "",
    url: str = "",
    user_agent: str = "",
    attribution_status: str = "unknown",
    prompt: str = "",
    locale: str = "",
    output_ref: str = "",
    citations: Sequence[Any] | None = None,
    reproducibility_limits: str = "",
    session_id: str = "",
    converted: bool = False,
    detail: Mapping[str, Any] | None = None,
    measurement_id: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Store one measurement of one kind. Kinds are never merged or summed."""
    name = _text(kind, 60)
    if name not in KINDS:
        raise VisibilityError("unknown_kind", f"unknown AI visibility kind: {kind!r}")
    stamp = _text(occurred_at, 60)
    if not stamp:
        raise VisibilityError("occurred_at_required", "a visibility measurement needs occurred_at")
    status = _text(attribution_status, 20) or "unknown"
    if status not in ATTRIBUTION_STATUSES:
        raise VisibilityError("bad_attribution", f"attribution_status must be one of {ATTRIBUTION_STATUSES}")
    payload: dict[str, Any] = dict(detail or {})
    surface_text = _text(surface, 120)
    agent_text = _text(user_agent, 300)
    prompt_text = _text(prompt, 2000)
    output_text = _text(output_ref, 400)
    limits_text = _text(reproducibility_limits, 500)
    provider_text = _text(provider, 120)
    session_text = _text(session_id, 120)
    converted_flag = bool(converted)
    if name == "crawler_request":
        if converted_flag:
            raise VisibilityError(
                "crawler_request_cannot_convert",
                "a crawler request is a server-log hit, not a conversion",
            )
        if not agent_text:
            raise VisibilityError("user_agent_required", "a crawler_request needs user_agent")
    elif name == "verified_crawler_identity":
        if status != "verified":
            raise VisibilityError(
                "attribution_required", "a verified crawler identity must carry attribution_status='verified'"
            )
        if not agent_text:
            raise VisibilityError("user_agent_required", "a verified crawler identity needs user_agent")
        if not _text(payload.get("verification_method"), 120):
            raise VisibilityError(
                "verification_method_required",
                "a verified crawler identity needs detail.verification_method",
            )
    elif name == "synthetic_citation_test":
        if not prompt_text:
            raise VisibilityError("prompt_required", "a synthetic citation test needs the prompt")
        if not output_text:
            raise VisibilityError("output_ref_required", "a synthetic citation test needs an output_ref")
        if not provider_text:
            raise VisibilityError("provider_required", "a synthetic citation test needs the provider/surface")
        if not limits_text:
            raise VisibilityError(
                "reproducibility_limits_required",
                "a synthetic citation test must state its reproducibility limits",
            )
    elif name == "ai_referral_visit":
        if not surface_text:
            raise VisibilityError("surface_required", "an AI referral visit needs the referring surface")
        if status == "unknown":
            raise VisibilityError(
                "attribution_required",
                "an AI referral visit must name its attribution (claimed, unverified or verified)",
            )
    elif name == "conversion_repeat":
        if not surface_text:
            raise VisibilityError("surface_required", "a conversion/repeat event needs the surface")
        if not session_text:
            raise VisibilityError("session_id_required", "a conversion/repeat event needs session_id")
    citation_list = list(citations or [])
    ident = _text(measurement_id, 80) or deterministic_id(
        "vis",
        name,
        stamp,
        surface_text,
        provider_text,
        _text(url, 500),
        session_text,
        prompt_text,
        output_text,
    )
    try:
        conn.execute(
            """
            INSERT INTO ai_visibility_events (
                measurement_id, kind, occurred_at, surface, provider, model_version, url,
                user_agent, attribution_status, prompt, locale, output_ref, citations_json,
                reproducibility_limits, session_id, converted, detail_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ident,
                name,
                stamp,
                surface_text,
                provider_text,
                _text(model_version, 120),
                _text(url, 500),
                agent_text,
                status,
                prompt_text,
                _text(locale, 40),
                output_text,
                _dumps(citation_list),
                limits_text,
                session_text,
                1 if converted_flag else 0,
                json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str),
                now or utc_now(),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise VisibilityError("duplicate_measurement", f"visibility measurement {ident} already exists") from exc
    conn.commit()
    row = conn.execute(
        "SELECT * FROM ai_visibility_events WHERE measurement_id = ?", (ident,)
    ).fetchone()
    data = _hydrate(row)
    data["created"] = True
    return data


def list_visibility_events(
    conn: sqlite3.Connection,
    *,
    kind: str = "",
    since: str = "",
    until: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if kind:
        if kind not in KINDS:
            raise VisibilityError("unknown_kind", f"unknown AI visibility kind: {kind!r}")
        clauses.append("kind = ?")
        params.append(kind)
    if since:
        clauses.append("occurred_at >= ?")
        params.append(_text(since, 60))
    if until:
        clauses.append("occurred_at <= ?")
        params.append(_text(until, 60))
    params.append(max(1, int(limit)))
    rows = conn.execute(
        f"SELECT * FROM ai_visibility_events WHERE {' AND '.join(clauses)} "
        "ORDER BY occurred_at, measurement_id LIMIT ?",
        tuple(params),
    ).fetchall()
    return [_hydrate(row) for row in rows]


def dashboard_labels() -> list[dict[str, Any]]:
    """The five dashboard labels, each separate and each explained (FR-066/FR-067)."""
    return [
        {
            "kind": kind,
            "label": KIND_META[kind]["label"],
            "meaning": KIND_META[kind]["meaning"],
            "counts_as_citation": KIND_META[kind]["counts_as_citation"],
            "separate": True,
        }
        for kind in KINDS
    ]


def visibility_summary(
    conn: sqlite3.Connection, *, since: str = "", until: str = ""
) -> dict[str, Any]:
    """Counts per kind, kept apart. There is no combined score — the field is ``None``."""
    events = list_visibility_events(conn, since=since, until=until, limit=1_000_000)
    by_kind: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        subset = [event for event in events if event["kind"] == kind]
        bucket: dict[str, Any] = {
            "label": KIND_META[kind]["label"],
            "meaning": KIND_META[kind]["meaning"],
            "count": len(subset),
            "attribution": {
                status: sum(1 for event in subset if event["attribution_status"] == status)
                for status in ATTRIBUTION_STATUSES
            },
        }
        if kind == "synthetic_citation_test":
            cited = sum(1 for event in subset if event.get("citations"))
            citations_total = sum(len(event.get("citations") or []) for event in subset)
            bucket["tests_with_citation"] = cited
            bucket["citation_rate"] = (round(cited / len(subset), 4) if subset else None)
            bucket["citations_total"] = citations_total
        if kind == "ai_referral_visit":
            bucket["by_surface"] = _count_by(subset, "surface")
        if kind == "conversion_repeat":
            converted = sum(1 for event in subset if event.get("converted"))
            bucket["converted"] = converted
            bucket["conversion_rate"] = (round(converted / len(subset), 4) if subset else None)
            bucket["by_surface"] = _count_by(subset, "surface")
        by_kind[kind] = bucket
    return {
        "kinds": by_kind,
        "total_events": len(events),
        "combined_score": None,
        "combined_score_reason": (
            "No universal AI visibility score is computed or marketed; the five kinds are "
            "different measurements with different evidence (FR-067, spec §14.9)."
        ),
        "labels": dashboard_labels(),
        "window": {"since": since, "until": until},
    }


def _count_by(events: Sequence[Mapping[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for event in events:
        key = str(event.get(field) or "") or "(unspecified)"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def audit_separation(summary: Mapping[str, Any]) -> dict[str, Any]:
    """FR-067 check over a summary: no combined score, every kind its own labelled bucket."""
    kinds = summary.get("kinds") or {}
    problems: list[str] = []
    if summary.get("combined_score") is not None:
        problems.append("combined_score_present")
    for kind in KINDS:
        bucket = kinds.get(kind)
        if not isinstance(bucket, Mapping):
            problems.append(f"missing_kind:{kind}")
            continue
        if bucket.get("label") != KIND_META[kind]["label"]:
            problems.append(f"label_mismatch:{kind}")
        if "score" in bucket:
            problems.append(f"score_field_present:{kind}")
    return {"passed": not problems, "problems": problems, "kinds_checked": len(KINDS)}
