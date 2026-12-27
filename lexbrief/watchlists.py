"""Watchlists and deduplicated legal alerts (R4, spec §8.8).

A watchlist is an owner-defined filter over legal instruments: optional keyword list,
jurisdictions, streams (T/C/L/W) and a minimum alert priority. When a legal instrument
is processed, ``emit_alerts_for_instrument`` matches active watchlists against the
instrument and its lifecycle events and writes one ``legal_alerts`` row per
(watchlist, instrument, event) — a deterministic dedupe key makes a repeated pass
return nothing.

Priority follows spec §8.8 exactly:

* **Critical** — a verified commencement/compliance deadline or binding order with
  immediate operational consequence (commencement events, verified stay/repeal).
* **High** — a verified significant Supreme Court, tribunal or regulatory development
  on a watched subject.
* **Normal** — a relevant new judgment or amendment with no immediate action.
* **Informational** — Bill progress, consultation, draft rules, corrigenda or
  anything not yet verified.

Deduplication rule (spec §8.8): a Bill passing another House is a new lifecycle event,
so it creates a new alert (``kind='update'`` pointing at the prior alert) rather than
being dropped as a duplicate; an unchanged copy of a judgment produces the same
lifecycle event and therefore the same dedupe key, so it is a duplicate and creates
nothing.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "PRIORITIES",
    "acknowledge_alert",
    "alert_counts",
    "classify_priority",
    "create_watchlist",
    "emit_alerts_for_instrument",
    "get_watchlist",
    "list_alerts",
    "list_watchlists",
    "match_watchlists",
    "update_watchlist",
]

PRIORITIES: tuple[str, ...] = ("Critical", "High", "Normal", "Informational")
_PRIORITY_RANK = {"Critical": 0, "High": 1, "Normal": 2, "Informational": 3}
_STREAMS = ("T", "C", "L", "W")
_ALERT_STATUSES = ("new", "acknowledged", "closed")

#: Events that describe a Bill moving through the legislature (spec §8.8:
#: "Informational: Bill progress, consultation, draft rules or secondary reporting").
_BILL_PROGRESS_EVENTS = frozenset(
    {
        "BILL_INTRODUCED",
        "HOUSE_PASSED",
        "REQUIRED_HOUSES_PASSED",
        "ASSENT_PENDING",
    }
)

#: Events that create a commencement or compliance deadline once verified.
_DEADLINE_EVENTS = frozenset(
    {"COMMENCEMENT_SPECIFIED", "PARTIALLY_IN_FORCE", "FULLY_IN_FORCE"}
)

#: Events that do not change the substantive legal position on their own.
_INTERPRETIVE_EVENTS = frozenset(
    {"FOLLOWED", "DISTINGUISHED", "CONSIDERED", "REFERRED", "OTHER"}
)

_REGULATORY_TYPES = frozenset(
    {"notification", "circular", "order", "rule", "regulation", "scheme"}
)


def _decode_watchlist(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["keywords"] = json.loads(item.pop("keywords_json", "[]") or "[]")
    item["jurisdictions"] = json.loads(item.pop("jurisdictions_json", "[]") or "[]")
    item["streams"] = json.loads(item.pop("streams_json", "[]") or "[]")
    item["active"] = bool(item.get("active"))
    return item


def _clean_keywords(keywords: Iterable[str] | str | None) -> list[str]:
    if keywords is None:
        return []
    if isinstance(keywords, str):
        parts = [part.strip() for part in keywords.split(",")]
    else:
        parts = [str(part).strip() for part in keywords]
    seen: list[str] = []
    for part in parts:
        if part and part.lower() not in {p.lower() for p in seen}:
            seen.append(part)
    return seen


def _clean_jurisdictions(values: Iterable[str] | str | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [part.strip() for part in values.split(",")]
    out: list[str] = []
    for value in values:
        code = str(value).strip().upper()
        if code and code not in out:
            out.append(code)
    return out


def _clean_streams(values: Iterable[str] | str | None) -> list[str]:
    if values is None:
        return ["L"]
    if isinstance(values, str):
        values = [part.strip() for part in values.split(",")]
    out: list[str] = []
    for value in values:
        code = str(value).strip().upper()
        if not code:
            continue
        if code not in _STREAMS:
            raise ValueError(f"unknown stream: {value!r} (allowed: {', '.join(_STREAMS)})")
        if code not in out:
            out.append(code)
    return out or ["L"]


# ---------------------------------------------------------------------------
# Watchlist CRUD
# ---------------------------------------------------------------------------


def create_watchlist(
    connection: sqlite3.Connection,
    *,
    name: str,
    keywords: Iterable[str] | str | None = None,
    jurisdictions: Iterable[str] | str | None = None,
    streams: Iterable[str] | str | None = ("L",),
    min_priority: str = "Informational",
    notes: str = "",
    active: bool = True,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Create a watchlist (idempotent on its name); returns the decoded row."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("a watchlist needs a name")
    if min_priority not in PRIORITIES:
        raise ValueError(f"unknown min_priority: {min_priority!r}")
    stamp = now or utc_now()
    watchlist_id = deterministic_id("wl", clean_name.lower())
    existing = connection.execute(
        "SELECT * FROM watchlists WHERE watchlist_id = ?", (watchlist_id,)
    ).fetchone()
    if existing:
        item = _decode_watchlist(existing)
        item["created"] = False
        return item
    connection.execute(
        """
        INSERT INTO watchlists(
            watchlist_id, name, keywords_json, jurisdictions_json, streams_json,
            min_priority, active, notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            watchlist_id,
            clean_name,
            json.dumps(_clean_keywords(keywords), ensure_ascii=False),
            json.dumps(_clean_jurisdictions(jurisdictions), ensure_ascii=False),
            json.dumps(_clean_streams(streams), ensure_ascii=False),
            min_priority,
            1 if active else 0,
            str(notes or ""),
            stamp,
            stamp,
        ),
    )
    audit_record(
        connection,
        "watchlist.created",
        actor=actor,
        entity_type="watchlist",
        entity_id=watchlist_id,
        detail={
            "name": clean_name,
            "keywords": _clean_keywords(keywords),
            "jurisdictions": _clean_jurisdictions(jurisdictions),
            "streams": _clean_streams(streams),
            "min_priority": min_priority,
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    item = _decode_watchlist(
        connection.execute(
            "SELECT * FROM watchlists WHERE watchlist_id = ?", (watchlist_id,)
        ).fetchone()
    )
    item["created"] = True
    return item


def update_watchlist(
    connection: sqlite3.Connection,
    watchlist_id: str,
    *,
    name: str | None = None,
    keywords: Iterable[str] | str | None = None,
    jurisdictions: Iterable[str] | str | None = None,
    streams: Iterable[str] | str | None = None,
    min_priority: str | None = None,
    notes: str | None = None,
    active: bool | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Update any supplied field of a watchlist; unknown id raises LookupError."""
    existing = connection.execute(
        "SELECT * FROM watchlists WHERE watchlist_id = ?", (watchlist_id,)
    ).fetchone()
    if not existing:
        raise LookupError(f"unknown watchlist: {watchlist_id}")
    stamp = now or utc_now()
    updates: dict[str, Any] = {}
    if name is not None:
        clean_name = str(name).strip()
        if not clean_name:
            raise ValueError("a watchlist needs a name")
        updates["name"] = clean_name
    if keywords is not None:
        updates["keywords_json"] = json.dumps(_clean_keywords(keywords), ensure_ascii=False)
    if jurisdictions is not None:
        updates["jurisdictions_json"] = json.dumps(
            _clean_jurisdictions(jurisdictions), ensure_ascii=False
        )
    if streams is not None:
        updates["streams_json"] = json.dumps(_clean_streams(streams), ensure_ascii=False)
    if min_priority is not None:
        if min_priority not in PRIORITIES:
            raise ValueError(f"unknown min_priority: {min_priority!r}")
        updates["min_priority"] = min_priority
    if notes is not None:
        updates["notes"] = str(notes)
    if active is not None:
        updates["active"] = 1 if active else 0
    if updates:
        assignments = ", ".join(f"{column} = ?" for column in updates)
        connection.execute(
            f"UPDATE watchlists SET {assignments}, updated_at = ? WHERE watchlist_id = ?",
            (*updates.values(), stamp, watchlist_id),
        )
        audit_record(
            connection,
            "watchlist.updated",
            actor=actor,
            entity_type="watchlist",
            entity_id=watchlist_id,
            detail=sorted(updates),
            source="legal",
            created_at=stamp,
        )
        connection.commit()
    item = _decode_watchlist(
        connection.execute(
            "SELECT * FROM watchlists WHERE watchlist_id = ?", (watchlist_id,)
        ).fetchone()
    )
    return item


def get_watchlist(connection: sqlite3.Connection, watchlist_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM watchlists WHERE watchlist_id = ?", (watchlist_id,)
    ).fetchone()
    return _decode_watchlist(row) if row else None


def list_watchlists(
    connection: sqlite3.Connection, *, active_only: bool = False
) -> list[dict[str, Any]]:
    where = " WHERE active = 1" if active_only else ""
    rows = connection.execute(
        f"SELECT * FROM watchlists{where} ORDER BY created_at, watchlist_id"
    ).fetchall()
    return [_decode_watchlist(row) for row in rows]


# ---------------------------------------------------------------------------
# Matching and priority (spec §8.8)
# ---------------------------------------------------------------------------


def _flatten_detail(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _flatten_detail(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _flatten_detail(item)
    elif value is not None:
        yield str(value)


def _instrument_haystack(instrument: dict[str, Any]) -> str:
    parts = [
        str(instrument.get("title") or ""),
        str(instrument.get("short_title") or ""),
        str(instrument.get("court") or ""),
        str(instrument.get("citation") or ""),
        str(instrument.get("case_number") or ""),
        str(instrument.get("jurisdiction") or ""),
        str(instrument.get("instrument_type") or ""),
    ]
    parts.extend(_flatten_detail(instrument.get("detail") or {}))
    return " ".join(parts).lower()


def _jurisdiction_matches(wanted: str, actual: str) -> bool:
    want = str(wanted or "").strip().upper()
    have = str(actual or "").strip().upper()
    if not want:
        return True
    if not have:
        return False
    return have == want or have.startswith(want + "-") or want.startswith(have + "-")


def _watchlist_matches(watchlist: dict[str, Any], instrument: dict[str, Any]) -> bool:
    if not watchlist.get("active"):
        return False
    streams = [str(s) for s in watchlist.get("streams") or []]
    stream = str(instrument.get("stream") or "L")
    if streams and stream not in streams:
        return False
    jurisdictions = [str(j) for j in watchlist.get("jurisdictions") or []]
    if jurisdictions and not any(
        _jurisdiction_matches(j, str(instrument.get("jurisdiction") or "")) for j in jurisdictions
    ):
        return False
    keywords = [str(k).strip().lower() for k in watchlist.get("keywords") or [] if str(k).strip()]
    if keywords:
        haystack = _instrument_haystack(instrument)
        if not any(keyword in haystack for keyword in keywords):
            return False
    return True


def match_watchlists(
    connection: sqlite3.Connection, instrument: dict[str, Any]
) -> list[dict[str, Any]]:
    """Active watchlists whose stream, jurisdiction and keyword filters match."""
    return [
        watchlist
        for watchlist in list_watchlists(connection, active_only=True)
        if _watchlist_matches(watchlist, instrument)
    ]


def classify_priority(
    instrument: dict[str, Any],
    event: dict[str, Any] | None,
    *,
    verification_status: str | None = None,
) -> str:
    """Classify one lifecycle event under spec §8.8.

    Unverified events never rise above Informational: only a verified commencement,
    binding order or regulatory direction can be Critical or High.
    """
    event_type = str((event or {}).get("event_type") or "").strip()
    verification = str(
        verification_status
        if verification_status is not None
        else (event or {}).get("verification_status")
        or instrument.get("verification_status")
        or "UNVERIFIED"
    )
    if verification != "VERIFIED":
        return "Informational"
    if event_type in _BILL_PROGRESS_EVENTS:
        return "Informational"
    if event_type in {"RESERVED", "RETURNED", "WITHDRAWN", "LAPSED", "CORRIGENDUM_ISSUED"}:
        return "Informational"
    if event_type in _INTERPRETIVE_EVENTS:
        return "Informational"
    if event_type in _DEADLINE_EVENTS:
        return "Critical"
    if event_type == "STAYED":
        return "Critical"
    if event_type == "REPEALED":
        has_date = bool(str((event or {}).get("event_date") or "").strip())
        return "Critical" if has_date else "High"
    if event_type in {"ASSENT_RECEIVED", "GAZETTE_PUBLISHED"}:
        return "Normal"
    if event_type in {"AMENDED", "SUPERSEDED"}:
        return "Normal"

    kind = str(instrument.get("instrument_type") or "")
    court = str(instrument.get("court") or "").lower()
    if event_type in {"JUDGMENT_DELIVERED", "ORDER_PASSED"}:
        if "supreme court" in court or "tribunal" in court:
            return "High"
        return "Normal"
    if event_type in {"APPEALED", "REVIEW_PENDING", "MODIFIED", "REVERSED", "OVERRULED"}:
        return "High" if ("supreme court" in court or "tribunal" in court) else "Normal"
    if kind in _REGULATORY_TYPES or event_type in {"PARTIALLY_IN_FORCE", "FULLY_IN_FORCE"}:
        return "High"
    return "Normal"


def _meets_min_priority(priority: str, min_priority: str) -> bool:
    return _PRIORITY_RANK.get(priority, 3) <= _PRIORITY_RANK.get(min_priority, 3)


def _event_label(event_type: str) -> str:
    return str(event_type or "").replace("_", " ").title()


def _alert_summary(instrument: dict[str, Any], event: dict[str, Any]) -> str:
    parts = [
        f"{_event_label(str(event.get('event_type') or ''))}",
        f"on {event.get('event_date')}" if event.get("event_date") else "date not recorded",
    ]
    if event.get("house"):
        parts.append(f"house: {event['house']}")
    if event.get("section_ref"):
        parts.append(f"section {event['section_ref']}")
    parts.append(f"state {event.get('state_before') or 'UNKNOWN'} -> {event.get('state_after') or 'UNKNOWN'}")
    parts.append(f"verification {event.get('verification_status') or instrument.get('verification_status')}")
    return "; ".join(parts)


def _decode_alert(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return dict(row)


# ---------------------------------------------------------------------------
# Alert emission, listing and acknowledgement
# ---------------------------------------------------------------------------


def emit_alerts_for_instrument(
    connection: sqlite3.Connection,
    instrument_id: str,
    *,
    events: Iterable[dict[str, Any]] | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> list[dict[str, Any]]:
    """Create deduplicated alerts for one instrument's material lifecycle events.

    ``events`` are the newly recorded lifecycle rows (as returned by
    ``legal.record_lifecycle_event``); when omitted, the stored material events are
    used. Returns only the alerts created by this call.
    """
    from lexbrief import legal as legal_mod

    instrument = legal_mod.get_instrument(connection, instrument_id)
    if not instrument:
        raise LookupError(f"unknown legal instrument: {instrument_id}")
    stamp = now or utc_now()
    if events is None:
        event_rows = [
            event
            for event in legal_mod.list_lifecycle_events(connection, instrument_id)
            if int(event.get("material") or 0) == 1
        ]
    else:
        event_rows = [dict(event) for event in events if event]
    usable = [
        event
        for event in event_rows
        if int(event.get("material") or 0) == 1 and int(event.get("transition_valid") or 0) == 1
    ]
    if not usable:
        return []
    watchlists = match_watchlists(connection, instrument)
    if not watchlists:
        return []
    created: list[dict[str, Any]] = []
    for watchlist in watchlists:
        watchlist_id = str(watchlist["watchlist_id"])
        min_priority = str(watchlist.get("min_priority") or "Informational")
        # Snapshot the latest existing alert before this batch: every alert created in
        # the same call is a new event on the same instrument, so it either starts a
        # new thread (no prior alert) or updates the pre-existing latest alert. Sibling
        # alerts created in this batch never chain to each other.
        prior = connection.execute(
            """
            SELECT alert_id FROM legal_alerts
             WHERE watchlist_id = ? AND instrument_id = ?
             ORDER BY created_at DESC, alert_id DESC LIMIT 1
            """,
            (watchlist_id, instrument_id),
        ).fetchone()
        prior_id = str(prior["alert_id"]) if prior else ""
        for event in usable:
            event_id = str(event.get("event_id") or "")
            if not event_id:
                continue
            priority = classify_priority(instrument, event)
            if not _meets_min_priority(priority, min_priority):
                continue
            dedupe_key = deterministic_id("lalert", watchlist_id, instrument_id, event_id)
            exists = connection.execute(
                "SELECT alert_id FROM legal_alerts WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
            if exists:
                continue
            alert_id = deterministic_id("lalt", watchlist_id, instrument_id, event_id)
            kind = "update" if prior_id else "new"
            update_of = prior_id
            title = f"{instrument.get('title') or instrument_id} — {_event_label(str(event.get('event_type') or ''))}"
            summary = _alert_summary(instrument, event)
            connection.execute(
                """
                INSERT INTO legal_alerts(
                    alert_id, watchlist_id, instrument_id, event_id, priority, kind,
                    update_of, title, summary, status, dedupe_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)
                """,
                (
                    alert_id,
                    watchlist_id,
                    instrument_id,
                    event_id,
                    priority,
                    kind,
                    update_of,
                    title,
                    summary,
                    dedupe_key,
                    stamp,
                    stamp,
                ),
            )
            audit_record(
                connection,
                "legal.alert_created",
                actor=actor,
                entity_type="legal_alert",
                entity_id=alert_id,
                detail={
                    "watchlist_id": watchlist_id,
                    "instrument_id": instrument_id,
                    "event_id": event_id,
                    "event_type": event.get("event_type"),
                    "priority": priority,
                    "kind": kind,
                    "update_of": update_of,
                },
                source="legal",
                created_at=stamp,
            )
            row = connection.execute(
                "SELECT * FROM legal_alerts WHERE alert_id = ?", (alert_id,)
            ).fetchone()
            created.append(_decode_alert(row))
    if created:
        connection.commit()
    return created


def list_alerts(
    connection: sqlite3.Connection,
    *,
    watchlist_id: str | None = None,
    instrument_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if watchlist_id:
        clauses.append("watchlist_id = ?")
        params.append(watchlist_id)
    if instrument_id:
        clauses.append("instrument_id = ?")
        params.append(instrument_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if priority:
        clauses.append("priority = ?")
        params.append(priority)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM legal_alerts{where} ORDER BY created_at, alert_id"
    if limit:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = connection.execute(sql, params).fetchall()
    return [_decode_alert(row) for row in rows]


def acknowledge_alert(
    connection: sqlite3.Connection,
    alert_id: str,
    *,
    status: str = "acknowledged",
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Move an alert to acknowledged or closed; other statuses are refused."""
    if status not in _ALERT_STATUSES:
        raise ValueError(f"unknown alert status: {status!r}")
    existing = connection.execute(
        "SELECT * FROM legal_alerts WHERE alert_id = ?", (alert_id,)
    ).fetchone()
    if not existing:
        raise LookupError(f"unknown legal alert: {alert_id}")
    stamp = now or utc_now()
    connection.execute(
        "UPDATE legal_alerts SET status = ?, updated_at = ? WHERE alert_id = ?",
        (status, stamp, alert_id),
    )
    audit_record(
        connection,
        "legal.alert_acknowledged",
        actor=actor,
        entity_type="legal_alert",
        entity_id=alert_id,
        detail={"status": status, "previous_status": existing["status"]},
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    return _decode_alert(
        connection.execute(
            "SELECT * FROM legal_alerts WHERE alert_id = ?", (alert_id,)
        ).fetchone()
    )


def alert_counts(connection: sqlite3.Connection) -> dict[str, Any]:
    """Open and total counts grouped by status and priority."""
    by_status = {status: 0 for status in _ALERT_STATUSES}
    by_priority = {priority: 0 for priority in PRIORITIES}
    for row in connection.execute(
        "SELECT status, COUNT(*) AS n FROM legal_alerts GROUP BY status"
    ).fetchall():
        by_status[str(row["status"])] = int(row["n"])
    for row in connection.execute(
        "SELECT priority, COUNT(*) AS n FROM legal_alerts GROUP BY priority"
    ).fetchall():
        by_priority[str(row["priority"])] = int(row["n"])
    return {
        "total": sum(by_status.values()),
        "open": by_status.get("new", 0),
        "by_status": by_status,
        "by_priority": by_priority,
    }
