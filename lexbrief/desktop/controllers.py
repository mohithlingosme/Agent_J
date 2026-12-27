"""Headless controller layer for the native desktop control centre (R10).

Spec LXB-ENG-SPEC-001 §4.5, §19.1-19.3, §26 R10; FR-008; FR-075.

This module imports no Qt and owns no business rule. A :class:`DesktopController` reads
the existing application services (the same ones the CLI and the Flask panel call) and
returns JSON-shaped *view models* that the Qt widgets in :mod:`lexbrief.desktop.app`
render. Every mutation goes through :meth:`DesktopController.perform_action`, which calls
the service that owns the rule and then appends an audit row with ``source="desktop"``.

Destinations (§19.1, in order):

1. Autopilot Control Room
2. Brand Studio
3. News and Trend Intelligence
4. Legal Intelligence
5. Research and Evidence
6. Expert Knowledge / RAG
7. Editorial Studio
8. Website Management
9. SEO and Search Console
10. LinkedIn Studio
11. Instagram Studio
12. Facebook Studio
13. YouTube and Video Studio
14. X and Threads Studio
15. Publishing Calendar and Queue
16. Analytics and ML Studio
17. API, Cost, Security and System Health

Controls in the control room (§19.2) report the state returned by
``lexbrief.distribute.controls`` / ``lexbrief.studio.publishing.controls_state`` and act
through ``lexbrief.studio.publishing.pause_control`` / ``resume_control`` — the desktop
never writes ``publish_controls`` itself. Each section is built independently: one
unreadable area becomes an ``error`` section with the exception text, never a blank page.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from lexbrief import budget, incidents, legal, notifications, observability, watchlists, website
from lexbrief.analytics import events as analytics_events
from lexbrief.analytics import ml as analytics_ml
from lexbrief.analytics import review as analytics_review
from lexbrief.analytics import visibility as analytics_visibility
from lexbrief.distribute import controls as distribute_controls
from lexbrief.evidence import ledger as evidence_ledger
from lexbrief.jobs import OPEN_STATUSES, JobStore
from lexbrief.seo import studio as seo_studio
from lexbrief.storage.repo import Repository
from lexbrief.studio import (
    audit,
    brand,
    campaigns,
    knowledge,
    newsroom,
    publishing,
    research,
    schedules,
    scripts,
    secret_backends,
)
from lexbrief.video import studio as video_studio

__all__ = [
    "ACTION_SPECS",
    "CONTROL_ROOM_SECTIONS",
    "DESTINATIONS",
    "DesktopController",
    "STATE_LABELS",
    "apply_view",
    "filter_items",
    "loading_view",
]

STATE_LABELS: dict[str, str] = {
    "ok": "OK",
    "warning": "Warning",
    "empty": "Empty",
    "error": "Error",
    "loading": "Loading",
}

#: §19.1 — exactly seventeen top-level destinations, in spec order.
DESTINATIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "autopilot",
        "order": 1,
        "title": "Autopilot Control Room",
        "description": "Global status, emergency pause, tasks, calendar, spend and health.",
    },
    {
        "id": "brand",
        "order": 2,
        "title": "Brand Studio",
        "description": "Brand profile, pillars, voice rules, audiences, series and templates.",
    },
    {
        "id": "news",
        "order": 3,
        "title": "News and Trend Intelligence",
        "description": "Research topics and sources.",
    },
    {
        "id": "legal",
        "order": 4,
        "title": "Legal Intelligence",
        "description": "Legal instruments, watchlists and alerts.",
    },
    {
        "id": "research",
        "order": 5,
        "title": "Research and Evidence",
        "description": "Evidence ledger totals and claims.",
    },
    {
        "id": "knowledge",
        "order": 6,
        "title": "Expert Knowledge / RAG",
        "description": "Knowledge entries and index state.",
    },
    {
        "id": "editorial",
        "order": 7,
        "title": "Editorial Studio",
        "description": "Campaigns, newsroom runs and scripts.",
    },
    {
        "id": "website",
        "order": 8,
        "title": "Website Management",
        "description": "Site pages and deploys.",
    },
    {
        "id": "seo",
        "order": 9,
        "title": "SEO and Search Console",
        "description": "Stored SEO records and items still without a record.",
    },
    {
        "id": "linkedin",
        "order": 10,
        "title": "LinkedIn Studio",
        "description": "LinkedIn channel readiness, accounts and publications.",
    },
    {
        "id": "instagram",
        "order": 11,
        "title": "Instagram Studio",
        "description": "Instagram channel readiness, accounts and publications.",
    },
    {
        "id": "facebook",
        "order": 12,
        "title": "Facebook Studio",
        "description": "Facebook channel readiness, accounts and publications.",
    },
    {
        "id": "youtube",
        "order": 13,
        "title": "YouTube and Video Studio",
        "description": "YouTube channel readiness, accounts, publications and video projects.",
    },
    {
        "id": "xthreads",
        "order": 14,
        "title": "X and Threads Studio",
        "description": "X and Threads channel readiness, accounts and publications.",
    },
    {
        "id": "calendar",
        "order": 15,
        "title": "Publishing Calendar and Queue",
        "description": "Upcoming publications, recorded publications and schedules.",
    },
    {
        "id": "analytics",
        "order": 16,
        "title": "Analytics and ML Studio",
        "description": "Recommendations, models, predictions, AI visibility and events.",
    },
    {
        "id": "system",
        "order": 17,
        "title": "API, Cost, Security and System Health",
        "description": "Health snapshot, queue, cost, security, provider and audit trail.",
    },
)

_DEST_BY_ID: dict[str, dict[str, Any]] = {entry["id"]: dict(entry) for entry in DESTINATIONS}

#: §19.2 — the sections a control room must display, in reading order.
CONTROL_ROOM_SECTIONS: tuple[tuple[str, str], ...] = (
    ("global", "Global status and emergency pause"),
    ("channels", "Per-channel enablement and pause"),
    ("scheduled", "Today's and next scheduled jobs"),
    ("tasks", "Running, blocked, failed, partial and stale tasks"),
    ("legal_alerts", "New legal alerts and priority developments"),
    ("drafts", "Drafts waiting for review"),
    ("calendar", "Upcoming publishing calendar"),
    ("publications", "Last verified publications"),
    ("sources", "Source health and data freshness"),
    ("api_spend", "API spend, warning and hard-stop state"),
    ("hosting_spend", "Hosting spend"),
    ("providers_connectors", "Provider and connector health"),
    ("incidents_notifications", "Incidents and notifications"),
    ("health", "Health alerts and errors"),
)

#: Every action the desktop offers. Each one maps to an existing service call in
#: :meth:`DesktopController.perform_action`; a button is only ever built from one of these.
ACTION_SPECS: dict[str, dict[str, Any]] = {
    "emergency.pause": {
        "label": "Emergency pause",
        "destructive": True,
        "requires_confirm": True,
        "description": "Stop all publishing (master pause).",
    },
    "emergency.resume": {
        "label": "Resume publishing",
        "destructive": False,
        "requires_confirm": True,
        "description": "Lift the master pause; per-channel holds stay as they are.",
    },
    "channel.pause": {
        "label": "Pause channel",
        "destructive": True,
        "requires_confirm": True,
        "description": "Hold one channel without touching the others.",
    },
    "channel.resume": {
        "label": "Resume channel",
        "destructive": False,
        "requires_confirm": True,
        "description": "Release one channel's own hold.",
    },
    "job.cancel": {
        "label": "Cancel job",
        "destructive": True,
        "requires_confirm": True,
        "description": "Cancel an open job in the durable job queue.",
    },
    "alert.acknowledge": {
        "label": "Acknowledge alert",
        "destructive": False,
        "requires_confirm": False,
        "description": "Mark a new legal alert acknowledged.",
    },
    "publication.cancel": {
        "label": "Cancel publication",
        "destructive": True,
        "requires_confirm": True,
        "description": "Cancel a publication that has not been dispatched.",
    },
    "schedule.toggle": {
        "label": "Enable or disable schedule",
        "destructive": False,
        "requires_confirm": True,
        "description": "Arm a schedule for its next occurrence or cancel its row.",
    },
}


# -- small helpers -------------------------------------------------------------


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _text(value: Any, limit: int | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        rendered = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    else:
        rendered = str(value)
    return rendered[:limit] if limit else rendered


def _cell(value: Any) -> Any:
    """A scalar for table display: bools become yes/no, nested values become JSON text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (str, int, float)):
        return value
    return _text(value)


def _first_text(mapping: Mapping[str, Any], keys: Iterable[str]) -> str:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, bool):
            if value:
                return "yes"
            continue
        if value not in (None, ""):
            return str(value)
    return ""


def _action(
    action_id: str,
    *,
    label: str = "",
    payload: Mapping[str, Any] | None = None,
    requires_confirm: bool | None = None,
) -> dict[str, Any]:
    spec = ACTION_SPECS[action_id]
    confirm = spec["requires_confirm"] if requires_confirm is None else bool(requires_confirm)
    return {
        "id": action_id,
        "label": label or spec["label"],
        "payload": dict(payload or {}),
        "destructive": bool(spec["destructive"]),
        "requires_confirm": confirm,
        "description": spec["description"],
    }


def _detail_rows(mapping: Mapping[str, Any], columns: Iterable[Mapping[str, str]]) -> list[dict[str, str]]:
    return [
        {"label": str(column.get("label") or column.get("key") or ""), "value": _text(mapping.get(column.get("key", ""), ""))}
        for column in columns
    ]


def _items_from_rows(
    rows: Iterable[Any],
    *,
    id_keys: Iterable[str],
    columns: Iterable[Mapping[str, str]],
    title_keys: Iterable[str] = ("title", "name", "headline"),
    state_keys: Iterable[str] = ("state", "status"),
    row_map: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
    action_fn: Callable[[Mapping[str, Any], Mapping[str, Any]], Iterable[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Turn service rows into view-model items with stable ids, cells and detail rows."""
    column_list = list(columns)
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(rows or []):
        row = dict(raw or {}) if isinstance(raw, Mapping) else {"value": raw}
        mapped = dict(row_map(row)) if row_map else row
        ident = _first_text(mapped, id_keys) or _first_text(row, id_keys) or f"item-{index + 1}"
        title = _first_text(mapped, title_keys) or _first_text(row, title_keys) or ident
        state = _first_text(mapped, state_keys) or _first_text(row, state_keys)
        item: dict[str, Any] = {
            "id": ident,
            "title": title,
            "state": state,
            "detail": _detail_rows(mapped, column_list),
            "actions": [],
        }
        for column in column_list:
            key = str(column["key"])
            # "detail" is reserved for the list of label/value rows shown in the
            # item detail pane; a column that happens to be keyed "detail" is stored
            # under "note" so the two never collide.
            item["note" if key == "detail" else key] = _cell(mapped.get(key, ""))
        if action_fn is not None:
            item["actions"] = [dict(entry) for entry in action_fn(row, mapped)]
        items.append(item)
    return items


def _rows_section(
    section_id: str,
    title: str,
    rows: Iterable[Any],
    *,
    id_keys: Iterable[str],
    columns: Iterable[Mapping[str, str]],
    source: str,
    title_keys: Iterable[str] = ("title", "name", "headline"),
    state_keys: Iterable[str] = ("state", "status"),
    empty_message: str = "",
    summary: str = "",
    warning: str = "",
    row_map: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
    action_fn: Callable[[Mapping[str, Any], Mapping[str, Any]], Iterable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    column_list = list(columns)
    items = _items_from_rows(
        rows,
        id_keys=id_keys,
        title_keys=title_keys,
        state_keys=state_keys,
        columns=column_list,
        row_map=row_map,
        action_fn=action_fn,
    )
    return _make_section(
        section_id,
        title,
        items=items,
        columns=column_list,
        summary=summary,
        empty_message=empty_message,
        warning=warning,
        source=source,
    )


def _make_section(
    section_id: str,
    title: str,
    *,
    items: Iterable[dict[str, Any]] | None = None,
    columns: Iterable[Mapping[str, str]] | None = None,
    summary: str = "",
    empty_message: str = "",
    warning: str = "",
    error: str = "",
    actions: Iterable[dict[str, Any]] | None = None,
    source: str = "",
    state: str | None = None,
) -> dict[str, Any]:
    item_list = [dict(item) for item in (items or [])]
    column_list = [dict(column) for column in (columns or [])]
    for item in item_list:
        item.setdefault("actions", [])
        item.setdefault("detail", [])
    if state is None:
        if error:
            state = "error"
        elif warning:
            state = "warning"
        elif not item_list:
            state = "empty"
        else:
            state = "ok"
    if not summary:
        summary = f"{len(item_list)} item(s)" if item_list else (empty_message or "Nothing recorded.")
    message = ""
    if state == "error":
        message = error or "Could not be read."
    elif state == "warning":
        message = warning
    elif state == "empty":
        message = empty_message or "Nothing recorded."
    return {
        "id": section_id,
        "title": title,
        "state": state,
        "state_label": STATE_LABELS.get(state, state),
        "summary": summary,
        "message": message,
        "error": error,
        "items": item_list,
        "columns": column_list,
        "actions": [dict(action) for action in (actions or [])],
        "source": source,
    }


def _guarded(
    section_id: str,
    title: str,
    source: str,
    build: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    try:
        section = build()
        section["source"] = section.get("source") or source
        return section
    except Exception as exc:  # noqa: BLE001 - a failed area is reported, never hidden
        return _make_section(
            section_id,
            title,
            items=[],
            columns=[],
            state="error",
            error=_error_text(exc),
            summary="Could not be read.",
            source=source,
        )


def _overall_state(sections: list[dict[str, Any]]) -> str:
    if not sections:
        return "empty"
    states = [section.get("state") for section in sections]
    if all(state == "error" for state in states):
        return "error"
    if any(state in ("error", "warning") for state in states):
        return "warning"
    if all(state == "empty" for state in states):
        return "empty"
    return "ok"


def _make_workspace(
    dest: Mapping[str, Any],
    sections: list[dict[str, Any]],
    *,
    now: str,
    filters: Iterable[tuple[str, str]] = (),
    source: str = "",
) -> dict[str, Any]:
    primary = next((section for section in sections if section["items"]), sections[0] if sections else None)
    columns = list(primary["columns"]) if primary else []
    items = list(primary["items"]) if primary else []
    filter_specs: list[dict[str, Any]] = []
    all_items = [item for section in sections for item in section["items"]]
    for key, label in filters:
        values = sorted(
            {
                _text(item.get(key, ""))
                for item in all_items
                if _text(item.get(key, "")) not in ("", "None")
            }
        )
        filter_specs.append(
            {
                "id": key,
                "key": key,
                "label": label,
                "options": [{"value": value, "label": value} for value in values],
            }
        )
    sort_options = [{"id": column["key"], "label": column["label"]} for column in columns]
    state = _overall_state(sections)
    item_count = sum(len(section["items"]) for section in sections)
    source_text = source or "; ".join(section["source"] for section in sections if section.get("source"))
    return {
        "id": dest["id"],
        "order": dest["order"],
        "title": dest["title"],
        "description": dest.get("description", ""),
        "generated_at": now,
        "state": state,
        "state_label": STATE_LABELS.get(state, state),
        "status_text": f"{dest['title']}: {STATE_LABELS.get(state, state)} — {len(sections)} section(s), {item_count} item(s).",
        "source": source_text,
        "sections": sections,
        "columns": columns,
        "items": items,
        "filters": filter_specs,
        "sort_options": sort_options,
        "actions": [],
        "empty_message": next((section["message"] for section in sections if section["state"] == "empty"), ""),
        "warning_message": "; ".join(
            section["message"] for section in sections if section["state"] == "warning" and section["message"]
        ),
        "error_message": "; ".join(
            section["message"] for section in sections if section["state"] == "error" and section["message"]
        ),
    }


def loading_view(destination_id: str) -> dict[str, Any]:
    """The view a screen shows while its controller call is in flight (§19.3 loading state)."""
    dest = _DEST_BY_ID[destination_id]
    return {
        "id": dest["id"],
        "order": dest["order"],
        "title": dest["title"],
        "description": dest.get("description", ""),
        "generated_at": "",
        "state": "loading",
        "state_label": STATE_LABELS["loading"],
        "status_text": f"{dest['title']}: Loading…",
        "source": "",
        "sections": [],
        "columns": [],
        "items": [],
        "filters": [],
        "sort_options": [],
        "actions": [],
        "empty_message": "",
        "warning_message": "",
        "error_message": "",
    }


def _search_text(item: Mapping[str, Any]) -> str:
    parts = [str(item.get("title", "")), str(item.get("id", "")), str(item.get("state", "")), str(item.get("kind", ""))]
    for key, value in item.items():
        if key in ("actions", "detail"):
            continue
        if isinstance(value, (str, int, float, bool)):
            parts.append(str(value))
    for entry in item.get("detail") or []:
        if isinstance(entry, Mapping):
            parts.append(str(entry.get("label", "")))
            parts.append(str(entry.get("value", "")))
    return " ".join(parts).lower()


def _sort_key(item: Mapping[str, Any], key: str) -> tuple[int, Any]:
    value = item.get(key, "")
    if isinstance(value, bool):
        return (0, float(value))
    if isinstance(value, (int, float)):
        return (0, float(value))
    text = "" if value is None else str(value)
    try:
        return (0, float(text))
    except ValueError:
        return (1, text.lower())


def filter_items(
    items: Iterable[Mapping[str, Any]],
    *,
    query: str = "",
    filters: Mapping[str, Any] | None = None,
    sort_key: str = "",
    descending: bool = False,
) -> list[dict[str, Any]]:
    """Pure search / filter / sort over view-model items (§19.3)."""
    needle = str(query or "").strip().lower()
    active = {
        str(key): str(value)
        for key, value in dict(filters or {}).items()
        if str(value or "").strip() not in ("", "all", "All")
    }
    selected: list[dict[str, Any]] = []
    for item in items:
        if needle and needle not in _search_text(item):
            continue
        if any(_text(item.get(key, "")) != value for key, value in active.items()):
            continue
        selected.append(dict(item))
    if sort_key:
        selected.sort(key=lambda item: _sort_key(item, sort_key), reverse=bool(descending))
    return selected


def apply_view(
    view: Mapping[str, Any],
    *,
    query: str = "",
    filters: Mapping[str, Any] | None = None,
    sort_key: str = "",
    descending: bool = False,
) -> dict[str, Any]:
    """Return a copy of ``view`` with every section's items searched, filtered and sorted."""
    result = copy.copy(dict(view))
    active = {
        str(key): str(value)
        for key, value in dict(filters or {}).items()
        if str(value or "").strip() not in ("", "all", "All")
    }
    sections: list[dict[str, Any]] = []
    for section in view.get("sections", []):
        new_section = copy.copy(dict(section))
        original = list(section.get("items", []))
        visible = filter_items(original, query=query, filters=active, sort_key=sort_key, descending=descending)
        new_section["items"] = visible
        new_section["shown"] = len(visible)
        new_section["total"] = len(original)
        new_section["filtered_empty"] = bool(
            section.get("state") in ("ok", "warning") and not visible and (query or active)
        )
        sections.append(new_section)
    result["sections"] = sections
    primary = next((s for s in sections if s["items"]), sections[0] if sections else None)
    if primary is None and view.get("sections"):
        primary = sections[0]
    result["items"] = list(primary["items"]) if primary else []
    result["columns"] = list(primary.get("columns", [])) if primary else []
    result["query"] = str(query or "")
    result["filters_applied"] = active
    result["sort_key"] = sort_key
    result["descending"] = bool(descending)
    return result


def _snap_data(snap: Mapping[str, Any]) -> dict[str, Any]:
    if snap.get("error"):
        raise RuntimeError(str(snap["error"]))
    return dict(snap.get("data") or {})


class DesktopController:
    """Service-facing facade over the existing LexBrief modules for the desktop window."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        settings: Any,
        *,
        actor: str = "owner",
        clock: Callable[[], Any] | None = None,
    ) -> None:
        self.conn = conn
        self.settings = settings
        self.actor = str(actor or "owner").strip() or "owner"
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._builders: dict[str, Callable[[datetime, str], dict[str, Any]]] = {
            "autopilot": self._control_room,
            "brand": self._brand,
            "news": self._news,
            "legal": self._legal,
            "research": self._research,
            "knowledge": self._knowledge,
            "editorial": self._editorial,
            "website": self._website,
            "seo": self._seo,
            "linkedin": lambda now_dt, now: self._channel("linkedin", ("linkedin",), now_dt, now),
            "instagram": lambda now_dt, now: self._channel("instagram", ("instagram",), now_dt, now),
            "facebook": lambda now_dt, now: self._channel("facebook", ("facebook",), now_dt, now),
            "youtube": lambda now_dt, now: self._channel("youtube", ("youtube",), now_dt, now, with_video=True),
            "xthreads": lambda now_dt, now: self._channel("xthreads", ("x", "threads"), now_dt, now),
            "calendar": self._calendar,
            "analytics": self._analytics,
            "system": self._system,
        }

    # -- clock -----------------------------------------------------------------

    def _now_dt(self) -> datetime:
        value = self._clock()
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        text = str(value or "").strip()
        if text:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    def _now_iso(self) -> str:
        return self._now_dt().astimezone(timezone.utc).isoformat(timespec="seconds")

    # -- public reads ----------------------------------------------------------

    def destinations(self) -> list[dict[str, Any]]:
        """The seventeen §19.1 destinations in order."""
        return [dict(entry) for entry in DESTINATIONS]

    def destination(self, destination_id: str) -> dict[str, Any]:
        """Build the view model for one destination. Never raises for a service failure."""
        if destination_id not in self._builders:
            raise KeyError(f"unknown destination: {destination_id!r}")
        dest = _DEST_BY_ID[destination_id]
        with self._lock:
            now_dt = self._now_dt()
            now = now_dt.astimezone(timezone.utc).isoformat(timespec="seconds")
            try:
                return self._builders[destination_id](now_dt, now)
            except Exception as exc:  # noqa: BLE001 - the window shows this as an error state
                section = _make_section(
                    "error",
                    dest["title"],
                    state="error",
                    error=_error_text(exc),
                    summary="Could not be read.",
                )
                return _make_workspace(dest, [section], now=now)

    def audit_tail(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            return audit.recent(self.conn, limit=limit)

    # -- shared reads ----------------------------------------------------------

    def _snapshot(self, now: str) -> dict[str, Any]:
        try:
            data = observability.health_snapshot(self.conn, self.settings, now=now)
            return {"data": data, "error": ""}
        except Exception as exc:  # noqa: BLE001 - reported in the section that needed it
            return {"data": None, "error": _error_text(exc)}

    def _finish(
        self,
        dest: Mapping[str, Any],
        sections: list[dict[str, Any]],
        now: str,
        *,
        filters: Iterable[tuple[str, str]] = (),
        source: str = "",
    ) -> dict[str, Any]:
        return _make_workspace(dest, sections, now=now, filters=filters, source=source)

    # -- 1. Autopilot Control Room --------------------------------------------

    def _control_room(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["autopilot"]
        snap = self._snapshot(now)
        try:
            controls_view = publishing.controls_state(conn)
            controls_error = ""
        except Exception as exc:  # noqa: BLE001
            controls_view, controls_error = None, _error_text(exc)

        sections: list[dict[str, Any]] = []

        # global status and emergency pause
        def build_global() -> dict[str, Any]:
            if controls_view is None:
                raise RuntimeError(controls_error)
            snap_data = _snap_data(snap)
            health_status = str(snap_data.get("status", "unknown"))
            alerts = list(snap_data.get("alerts") or [])
            paused = bool(controls_view.get("paused"))
            columns = [
                {"key": "status", "label": "Status"},
                {"key": "health", "label": "Health"},
                {"key": "alerts", "label": "Alerts"},
                {"key": "actor", "label": "Changed by"},
                {"key": "changed_at", "label": "Changed at"},
                {"key": "reason", "label": "Reason"},
            ]
            item = {
                "id": "global",
                "title": "Emergency pause is ON" if paused else "Publishing is not paused",
                "state": "paused" if paused else "active",
                "status": "paused" if paused else "active",
                "health": health_status,
                "alerts": len(alerts),
                "actor": str(controls_view.get("actor") or ""),
                "changed_at": str(controls_view.get("changed_at") or ""),
                "reason": str(controls_view.get("reason") or ""),
            }
            item["detail"] = _detail_rows(item, columns)
            if paused:
                actions = [_action("emergency.resume", label="Resume publishing")]
            else:
                actions = [_action("emergency.pause", label="Emergency pause")]
            warning = ""
            if health_status in ("degraded", "critical"):
                warning = f"System health is {health_status} ({len(alerts)} alert(s))."
            return _make_section(
                "global",
                "Global status and emergency pause",
                items=[item],
                columns=columns,
                summary=(
                    f"health {health_status}; master pause {'ON' if paused else 'off'};"
                    f" {len(alerts)} alert(s)"
                ),
                warning=warning,
                actions=actions,
                source="lexbrief.studio.publishing.controls_state + lexbrief.observability.health_snapshot",
            )

        sections.append(_guarded("global", "Global status and emergency pause", "lexbrief.studio.publishing", build_global))

        # per-channel enablement and pause
        def build_channels() -> dict[str, Any]:
            if controls_view is None:
                raise RuntimeError(controls_error)
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "state", "label": "State"},
                {"key": "automatic", "label": "Automatic"},
                {"key": "paused", "label": "Own pause"},
                {"key": "blocked", "label": "Blocked"},
                {"key": "reason", "label": "Reason"},
                {"key": "changed_at", "label": "Changed at"},
            ]
            items: list[dict[str, Any]] = []
            for name in sorted((controls_view.get("platforms") or {}).keys()):
                entry = dict((controls_view.get("platforms") or {}).get(name) or {})
                paused = bool(entry.get("paused"))
                blocked = bool(entry.get("blocked"))
                state = "blocked" if blocked else "active"
                item = {
                    "id": name,
                    "title": name,
                    "platform": name,
                    "state": state,
                    "automatic": "yes" if entry.get("automatic") else "no",
                    "paused": "yes" if paused else "no",
                    "blocked": "yes" if blocked else "no",
                    "reason": str(entry.get("reason") or ""),
                    "changed_at": str(entry.get("changed_at") or ""),
                }
                item["detail"] = _detail_rows(item, columns)
                if paused:
                    item["actions"] = [_action("channel.resume", label=f"Resume {name}", payload={"platform": name})]
                else:
                    item["actions"] = [_action("channel.pause", label=f"Pause {name}", payload={"platform": name})]
                items.append(item)
            blocked_names = [item["platform"] for item in items if item["blocked"] == "yes"]
            warning = f"{len(blocked_names)} channel(s) blocked: {', '.join(blocked_names)}." if blocked_names else ""
            automatic = [item["platform"] for item in items if item["automatic"] == "yes"]
            return _make_section(
                "channels",
                "Per-channel enablement and pause",
                items=items,
                columns=columns,
                summary=f"{len(items)} channel(s); {len(blocked_names)} blocked; automatic on: {', '.join(automatic) or 'none'}",
                warning=warning,
                empty_message="No channel controls are recorded.",
                source="lexbrief.studio.publishing.controls_state",
            )

        sections.append(_guarded("channels", "Per-channel enablement and pause", "lexbrief.studio.publishing", build_channels))

        # today's and next scheduled jobs
        def build_scheduled() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            sched = snap_data.get("schedules")
            if sched is None:
                raise RuntimeError(snap.get("error") or "schedules area unavailable")
            today = now_dt.astimezone(timezone.utc).date().isoformat()
            items: list[dict[str, Any]] = []
            due = 0
            for entry in sched.get("items") or []:
                sid = str(entry.get("schedule_id") or "")
                enabled = bool(entry.get("enabled"))
                next_run = str(entry.get("next_run_at") or "")
                is_today = bool(next_run) and next_run[:10] == today
                is_due = bool(entry.get("due_now"))
                if is_due:
                    due += 1
                state = "due" if is_due else ("disabled" if not enabled else ("today" if is_today else "scheduled"))
                item = {
                    "id": sid,
                    "title": str(entry.get("name") or sid or "schedule"),
                    "schedule": str(entry.get("name") or sid),
                    "task": str(entry.get("task") or ""),
                    "next_run_at": next_run,
                    "today": "yes" if is_today else "no",
                    "enabled": "yes" if enabled else "no",
                    "last_outcome": str(entry.get("last_outcome") or ""),
                    "state": state,
                }
                item["detail"] = _detail_rows(item, [
                    {"key": "schedule", "label": "Schedule"},
                    {"key": "task", "label": "Task"},
                    {"key": "next_run_at", "label": "Next run"},
                    {"key": "today", "label": "Today"},
                    {"key": "enabled", "label": "Enabled"},
                    {"key": "last_outcome", "label": "Last outcome"},
                    {"key": "state", "label": "State"},
                ])
                item["actions"] = [
                    _action(
                        "schedule.toggle",
                        label="Disable schedule" if enabled else "Enable schedule",
                        payload={"schedule_id": sid, "enabled": not enabled},
                    )
                ]
                items.append(item)
            items.sort(key=lambda it: (it["enabled"] != "yes", it["next_run_at"] or "9999"))
            columns = [
                {"key": "schedule", "label": "Schedule"},
                {"key": "task", "label": "Task"},
                {"key": "next_run_at", "label": "Next run"},
                {"key": "today", "label": "Today"},
                {"key": "enabled", "label": "Enabled"},
                {"key": "last_outcome", "label": "Last outcome"},
                {"key": "state", "label": "State"},
            ]
            today_count = sum(1 for item in items if item["today"] == "yes")
            warning = f"{due} enabled schedule(s) are due now or past due." if due else ""
            return _make_section(
                "scheduled",
                "Today's and next scheduled jobs",
                items=items,
                columns=columns,
                summary=f"{len(items)} schedule(s); {today_count} today; {due} due now",
                empty_message="No scheduled jobs are recorded.",
                warning=warning,
                source="lexbrief.studio.schedules via observability",
            )

        sections.append(_guarded("scheduled", "Today's and next scheduled jobs", "lexbrief.studio.schedules", build_scheduled))

        # running, blocked, failed, partial and stale tasks (FR-008)
        def build_tasks() -> dict[str, Any]:
            items: list[dict[str, Any]] = []
            problems: list[str] = []
            sources_ok = 0
            try:
                jobs = JobStore(conn).list(limit=100)
                sources_ok += 1
                for job in jobs:
                    status = str(job.get("status") or "")
                    if status in ("ok", "cancelled"):
                        continue
                    job_id = str(job.get("job_id") or "")
                    lease = str(job.get("lease_expires_at") or "")
                    if status == "running" and lease and lease <= now:
                        kind = "stale"
                    elif status in ("error", "abandoned"):
                        kind = "failed"
                    elif status == "running":
                        kind = "running"
                    elif status in ("queued", "deferred"):
                        kind = "queued"
                    else:
                        kind = status or "queued"
                    item = {
                        "id": f"job:{job_id}",
                        "kind": kind,
                        "title": str(job.get("title") or job.get("kind") or job_id),
                        "source": "job",
                        "status": status,
                        "updated_at": str(job.get("updated_at") or job.get("created_at") or ""),
                        "error": str(job.get("error") or ""),
                    }
                    item["detail"] = _detail_rows(item, [
                        {"key": "kind", "label": "Kind"},
                        {"key": "source", "label": "Source"},
                        {"key": "title", "label": "Task"},
                        {"key": "status", "label": "Status"},
                        {"key": "error", "label": "Detail"},
                        {"key": "updated_at", "label": "Updated"},
                    ]) + [
                        {"label": "Job id", "value": job_id},
                        {"label": "Job kind", "value": str(job.get("kind") or "")},
                        {"label": "Attempts", "value": str(job.get("attempts", 0))},
                        {"label": "Lease expires", "value": lease},
                    ]
                    if status in OPEN_STATUSES:
                        item["actions"] = [_action("job.cancel", label="Cancel job", payload={"job_id": job_id})]
                    items.append(item)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"jobs: {_error_text(exc)}")

            try:
                runs = newsroom.list_runs(conn, limit=10)
                sources_ok += 1
                for run in runs:
                    run_status = str(run.get("status") or "")
                    stages = list(run.get("stages") or [])
                    blocked_stages = [s for s in stages if str(s.get("status")) == "blocked"]
                    failed_stages = [s for s in stages if str(s.get("status")) == "failed"]
                    if run_status == "blocked" or blocked_stages:
                        kind = "blocked"
                    elif run_status == "failed" or failed_stages:
                        kind = "failed"
                    elif run_status == "running":
                        kind = "running"
                    elif run_status == "queued":
                        kind = "queued"
                    elif run_status == "awaiting_approval":
                        kind = "awaiting"
                    else:
                        continue
                    run_id = str(run.get("run_id") or "")
                    error = str(run.get("error") or "")
                    if not error:
                        for stage in blocked_stages + failed_stages:
                            if stage.get("error"):
                                error = str(stage.get("error"))
                                break
                    done = sum(1 for s in stages if str(s.get("status")) == "done")
                    item = {
                        "id": f"run:{run_id}",
                        "kind": kind,
                        "title": f"Newsroom run {run_id}",
                        "source": "newsroom",
                        "status": run_status,
                        "updated_at": str(run.get("updated_at") or run.get("created_at") or ""),
                        "error": error,
                    }
                    item["detail"] = _detail_rows(item, [
                        {"key": "kind", "label": "Kind"},
                        {"key": "source", "label": "Source"},
                        {"key": "title", "label": "Task"},
                        {"key": "status", "label": "Status"},
                        {"key": "error", "label": "Detail"},
                        {"key": "updated_at", "label": "Updated"},
                    ]) + [
                        {"label": "Run id", "value": run_id},
                        {"label": "Stages done", "value": f"{done}/{len(stages)}"},
                        {"label": "Blocked stages", "value": ", ".join(str(s.get("stage") or "") for s in blocked_stages)},
                        {"label": "Failed stages", "value": ", ".join(str(s.get("stage") or "") for s in failed_stages)},
                    ]
                    items.append(item)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"newsroom: {_error_text(exc)}")

            try:
                report_path = Path(self.settings.reports_root) / "journalist" / "latest.json"
                if report_path.exists():
                    payload = json.loads(report_path.read_text(encoding="utf-8"))
                    if isinstance(payload, dict):
                        report_status = str(payload.get("status") or "")
                        attention = bool(payload.get("attention"))
                        if report_status in ("failed", "partial", "skipped") or (
                            attention and report_status != "ok"
                        ):
                            kind = "failed" if report_status == "failed" else "partial"
                            run_id = str(payload.get("run_id") or "latest")
                            errors = payload.get("errors") or []
                            if isinstance(errors, list):
                                error_text = "; ".join(str(e) for e in errors[:3])
                            else:
                                error_text = str(errors)
                            item = {
                                "id": f"report:{run_id}",
                                "kind": kind,
                                "title": f"Journalist run {run_id}",
                                "source": "orchestrator",
                                "status": report_status,
                                "updated_at": str(payload.get("finished_at") or payload.get("started_at") or ""),
                                "error": error_text,
                            }
                            item["detail"] = _detail_rows(item, [
                                {"key": "kind", "label": "Kind"},
                                {"key": "source", "label": "Source"},
                                {"key": "title", "label": "Task"},
                                {"key": "status", "label": "Status"},
                                {"key": "error", "label": "Detail"},
                                {"key": "updated_at", "label": "Updated"},
                            ]) + [{"label": "Report", "value": report_path.name}]
                            items.append(item)
                sources_ok += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"orchestrator: {_error_text(exc)}")

            snap_data = snap.get("data") if not snap.get("error") else {}
            workers = dict((snap_data or {}).get("workers") or {})
            for name in workers.get("stale") or []:
                item = {
                    "id": f"worker:{name}",
                    "kind": "stale",
                    "title": f"Worker {name} stopped heartbeating",
                    "source": "worker",
                    "status": "stale",
                    "updated_at": "",
                    "error": "",
                }
                item["detail"] = [
                    {"label": "Kind", "value": "stale"},
                    {"label": "Source", "value": "worker"},
                    {"label": "Worker", "value": str(name)},
                ]
                items.append(item)

            if sources_ok == 0 and problems:
                raise RuntimeError("; ".join(problems))
            order = {"failed": 0, "blocked": 1, "stale": 2, "partial": 3, "running": 4, "awaiting": 5, "queued": 6}
            items.sort(key=lambda it: (order.get(str(it["kind"]), 9), str(it.get("updated_at") or "")))
            columns = [
                {"key": "kind", "label": "Kind"},
                {"key": "source", "label": "Source"},
                {"key": "title", "label": "Task"},
                {"key": "status", "label": "Status"},
                {"key": "updated_at", "label": "Updated"},
                {"key": "error", "label": "Detail"},
            ]
            counts_text = ", ".join(
                f"{name}={sum(1 for it in items if it['kind'] == name)}"
                for name in ("failed", "blocked", "stale", "partial", "running", "awaiting", "queued")
                if any(it["kind"] == name for it in items)
            )
            summary = f"{len(items)} task(s): {counts_text}" if items else "No open or problem tasks."
            attention = sum(1 for it in items if it["kind"] in ("failed", "blocked", "stale", "partial"))
            warning = ""
            if problems:
                warning = "Some task sources could not be read: " + "; ".join(problems)
            elif attention:
                warning = f"{attention} task(s) need attention: {counts_text}."
            return _make_section(
                "tasks",
                "Running, blocked, failed, partial and stale tasks",
                items=items,
                columns=columns,
                summary=summary,
                empty_message="No open or problem tasks.",
                warning=warning,
                source="lexbrief.jobs.JobStore + lexbrief.studio.newsroom + orchestrator latest report",
            )

        sections.append(_guarded("tasks", "Running, blocked, failed, partial and stale tasks", "lexbrief.jobs", build_tasks))

        # new legal alerts and priority developments
        def build_legal_alerts() -> dict[str, Any]:
            alerts = watchlists.list_alerts(conn, status="new", limit=50)
            counts = watchlists.alert_counts(conn)
            columns = [
                {"key": "title", "label": "Alert"},
                {"key": "priority", "label": "Priority"},
                {"key": "kind", "label": "Kind"},
                {"key": "status", "label": "Status"},
                {"key": "created_at", "label": "Created"},
            ]

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                alert_id = str(row.get("alert_id") or "")
                if str(row.get("status") or "") != "new" or not alert_id:
                    return []
                return [_action("alert.acknowledge", label="Acknowledge", payload={"alert_id": alert_id})]

            items = _items_from_rows(
                alerts,
                id_keys=("alert_id",),
                title_keys=("title", "summary", "instrument_id", "alert_id"),
                state_keys=("status",),
                columns=columns,
                row_map=lambda row: {
                    "alert_id": row.get("alert_id", ""),
                    "title": row.get("title") or row.get("summary") or row.get("instrument_id") or row.get("alert_id", ""),
                    "priority": row.get("priority", ""),
                    "kind": row.get("kind", ""),
                    "status": row.get("status", ""),
                    "created_at": row.get("created_at", ""),
                    "detail_json": row.get("summary", ""),
                },
                action_fn=action_fn,
            )
            items.sort(key=lambda it: str(it.get("created_at") or ""), reverse=True)
            open_total = int(counts.get("open") or counts.get("new") or 0) if isinstance(counts, dict) else 0
            summary = f"{len(items)} new alert(s)" + (f" of {open_total} open" if open_total else "")
            warning = f"{len(items)} legal alert(s) are waiting for acknowledgement." if items else ""
            return _make_section(
                "legal_alerts",
                "New legal alerts and priority developments",
                items=items,
                columns=columns,
                summary=summary,
                empty_message="No new legal alerts.",
                warning=warning,
                source="lexbrief.watchlists.list_alerts",
            )

        sections.append(_guarded("legal_alerts", "New legal alerts and priority developments", "lexbrief.watchlists", build_legal_alerts))

        # drafts waiting for review
        def build_drafts() -> dict[str, Any]:
            items: list[dict[str, Any]] = []
            problems: list[str] = []
            try:
                for campaign in campaigns.list_campaigns(conn, state="AWAITING_CAMPAIGN_APPROVAL", limit=50):
                    cid = str(campaign.get("campaign_id") or "")
                    item = {
                        "id": f"campaign:{cid}",
                        "kind": "campaign",
                        "title": str(campaign.get("title") or cid),
                        "state": str(campaign.get("state") or ""),
                        "updated_at": str(campaign.get("updated_at") or campaign.get("created_at") or ""),
                    }
                    item["detail"] = [
                        {"label": "Kind", "value": "campaign"},
                        {"label": "Campaign", "value": cid},
                        {"label": "State", "value": item["state"]},
                        {"label": "Updated", "value": item["updated_at"]},
                    ]
                    items.append(item)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"campaigns: {_error_text(exc)}")
            try:
                for brief_row in Repository(conn).list_pending(limit=50):
                    bid = str(brief_row.get("brief_id") or "")
                    item = {
                        "id": f"brief:{bid}",
                        "kind": "brief",
                        "title": str(brief_row.get("headline") or bid),
                        "state": str(brief_row.get("publish_status") or brief_row.get("review_status") or ""),
                        "updated_at": str(brief_row.get("created_at") or brief_row.get("updated_at") or ""),
                    }
                    item["detail"] = [
                        {"label": "Kind", "value": "brief"},
                        {"label": "Brief", "value": bid},
                        {"label": "Review status", "value": str(brief_row.get("review_status") or "")},
                        {"label": "Publish status", "value": str(brief_row.get("publish_status") or "")},
                        {"label": "Created", "value": str(brief_row.get("created_at") or "")},
                    ]
                    items.append(item)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"briefs: {_error_text(exc)}")
            if not items and problems and len(problems) >= 2:
                raise RuntimeError("; ".join(problems))
            columns = [
                {"key": "kind", "label": "Kind"},
                {"key": "title", "label": "Draft"},
                {"key": "state", "label": "State"},
                {"key": "updated_at", "label": "Updated"},
            ]
            warning = "; ".join(problems) if problems else ""
            return _make_section(
                "drafts",
                "Drafts waiting for review",
                items=items,
                columns=columns,
                summary=f"{len(items)} draft(s) waiting for review",
                empty_message="No drafts are waiting for review.",
                warning=warning,
                source="lexbrief.studio.campaigns + LexBrief repository pending briefs",
            )

        sections.append(_guarded("drafts", "Drafts waiting for review", "lexbrief.studio.campaigns", build_drafts))

        # upcoming publishing calendar
        def build_calendar() -> dict[str, Any]:
            rows = publishing.upcoming_publications(conn, now=now, limit=20)
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "schedule_display", "label": "Scheduled"},
                {"key": "state", "label": "State"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                return {
                    "publication_id": row.get("publication_id", ""),
                    "platform": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "schedule_display": row.get("schedule_display") or row.get("schedule_at", ""),
                    "state": row.get("state", ""),
                }

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                pid = str(row.get("publication_id") or "")
                if not pid or str(row.get("state") or "") not in ("ready", "scheduled", "failed", "needs_correction"):
                    return []
                return [_action("publication.cancel", label="Cancel publication", payload={"publication_id": pid})]

            items = _items_from_rows(
                rows,
                id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"),
                state_keys=("state",),
                columns=columns,
                row_map=row_map,
                action_fn=action_fn,
            )
            return _make_section(
                "calendar",
                "Upcoming publishing calendar",
                items=items,
                columns=columns,
                summary=f"{len(items)} scheduled publication(s) ahead",
                empty_message="No publications are scheduled ahead.",
                source="lexbrief.studio.publishing.upcoming_publications",
            )

        sections.append(_guarded("calendar", "Upcoming publishing calendar", "lexbrief.studio.publishing", build_calendar))

        # last verified publications
        def build_publications() -> dict[str, Any]:
            rows = publishing.list_publications(conn, state="published", limit=50)
            verified_rows = [row for row in rows if row.get("verified")]
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "published_at", "label": "Published"},
                {"key": "verified", "label": "Verified"},
                {"key": "url", "label": "URL"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                return {
                    "publication_id": row.get("publication_id", ""),
                    "platform": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "published_at": row.get("published_at") or row.get("updated_at", ""),
                    "verified": "yes" if row.get("verified") else "no",
                    "url": row.get("url", ""),
                }

            items = _items_from_rows(
                verified_rows,
                id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"),
                state_keys=("state",),
                columns=columns,
                row_map=row_map,
            )
            published_total = len(rows)
            note = f"{len(items)} verified of {published_total} published"
            if published_total and not items:
                note += "; verified state is not recorded for these rows"
            return _make_section(
                "publications",
                "Last verified publications",
                items=items,
                columns=columns,
                summary=note,
                empty_message="No verified publications are recorded.",
                source="lexbrief.studio.publishing.list_publications",
            )

        sections.append(_guarded("publications", "Last verified publications", "lexbrief.studio.publishing", build_publications))

        # source health and data freshness
        def build_sources() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            source_view = snap_data.get("sources")
            if source_view is None:
                raise RuntimeError(snap.get("error") or "sources area unavailable")
            columns = [
                {"key": "source", "label": "Source"},
                {"key": "state", "label": "State"},
                {"key": "checked_at", "label": "Last checked"},
                {"key": "http_status", "label": "HTTP"},
                {"key": "items", "label": "Items"},
                {"key": "new_items", "label": "New"},
                {"key": "failures", "label": "Failures"},
                {"key": "detail", "label": "Detail"},
            ]
            items = _items_from_rows(
                source_view.get("items") or [],
                id_keys=("source",),
                title_keys=("source",),
                state_keys=("state",),
                columns=columns,
            )
            tally = dict(source_view.get("tally") or {})
            failing = int(tally.get("failing") or 0)
            stale = int(tally.get("stale") or 0)
            warning = ""
            if failing or stale:
                warning = f"{failing} source(s) failing, {stale} stale out of {len(items)} observed."
            return _make_section(
                "sources",
                "Source health and data freshness",
                items=items,
                columns=columns,
                summary=f"{len(items)} observed; failing={failing}; stale={stale}",
                empty_message="No source health observations are recorded; a source with no row is unobserved, not healthy.",
                warning=warning,
                source="lexbrief.observability.health_snapshot (sources)",
            )

        sections.append(_guarded("sources", "Source health and data freshness", "lexbrief.observability", build_sources))

        # API spend, warning and hard-stop state
        def build_api_spend() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            cost = snap_data.get("cost") or {}
            api = cost.get("api")
            if not api:
                raise RuntimeError(snap.get("error") or "cost area unavailable")
            columns = [
                {"key": "month", "label": "Month"},
                {"key": "inr", "label": "Spent (INR)"},
                {"key": "budget_inr", "label": "Budget (INR)"},
                {"key": "warn_inr", "label": "Warning at (INR)"},
                {"key": "automation_stop_inr", "label": "Hard stop (INR)"},
                {"key": "remaining_total_inr", "label": "Remaining (INR)"},
                {"key": "state", "label": "State"},
            ]
            row = {
                "month": api.get("month", ""),
                "inr": api.get("inr", 0.0),
                "budget_inr": api.get("budget_inr", budget.BUDGET_INR),
                "warn_inr": api.get("warn_inr", budget.WARN_INR),
                "automation_stop_inr": api.get("automation_stop_inr", budget.AUTOMATION_STOP_INR),
                "remaining_total_inr": api.get("remaining_total_inr", 0.0),
                "state": api.get("state", ""),
                "usd": api.get("usd", 0.0),
                "calls": api.get("calls", 0),
                "remaining_automation_inr": api.get("remaining_automation_inr", 0.0),
                "owner_reserve_inr": api.get("owner_reserve_inr", budget.OWNER_RESERVE_INR),
            }
            item = {
                "id": "api-spend",
                "title": f"API spend {row['month']}",
                "state": str(row["state"]),
            }
            for column in columns:
                item[column["key"]] = _cell(row.get(column["key"], ""))
            item["detail"] = _detail_rows(row, columns) + [
                {"label": "Calls", "value": str(row["calls"])},
                {"label": "Spent (USD)", "value": str(row["usd"])},
                {"label": "Remaining before hard stop (INR)", "value": str(row["remaining_automation_inr"])},
                {"label": "Owner reserve (INR)", "value": str(row["owner_reserve_inr"])},
            ]
            state = str(row["state"])
            warning = ""
            if state == budget.REFUSE:
                warning = (
                    f"AI spend INR {float(row['inr']):.2f} has reached the hard stop of INR"
                    f" {float(row['automation_stop_inr']):.0f}; automation is refused."
                )
            elif state == budget.WARN:
                warning = (
                    f"AI spend INR {float(row['inr']):.2f} is in the warning band from INR"
                    f" {float(row['warn_inr']):.0f}."
                )
            return _make_section(
                "api_spend",
                "API spend, warning and hard-stop state",
                items=[item],
                columns=columns,
                summary=(
                    f"INR {float(row['inr']):.2f} of INR {float(row['budget_inr']):.0f} ({state});"
                    f" warning {float(row['warn_inr']):.0f}, hard stop {float(row['automation_stop_inr']):.0f}"
                ),
                warning=warning,
                source="lexbrief.budget via observability.health_snapshot",
            )

        sections.append(_guarded("api_spend", "API spend, warning and hard-stop state", "lexbrief.budget", build_api_spend))

        # hosting spend
        def build_hosting_spend() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            cost = snap_data.get("cost") or {}
            hosting = cost.get("hosting")
            if not hosting:
                raise RuntimeError(snap.get("error") or "hosting cost area unavailable")
            columns = [
                {"key": "month", "label": "Month"},
                {"key": "spent_inr", "label": "Spent (INR)"},
                {"key": "budget_inr", "label": "Budget (INR)"},
                {"key": "remaining_inr", "label": "Remaining (INR)"},
                {"key": "entries", "label": "Entries"},
                {"key": "state", "label": "State"},
            ]
            item = {
                "id": "hosting-spend",
                "title": f"Hosting spend {hosting.get('month', '')}",
                "state": str(hosting.get("state") or ""),
            }
            for column in columns:
                item[column["key"]] = _cell(hosting.get(column["key"], ""))
            item["detail"] = _detail_rows(hosting, columns)
            over = bool(hosting.get("over_budget"))
            warning = str(hosting.get("warning") or "") if over or str(hosting.get("state") or "") not in ("ok", "") else ""
            return _make_section(
                "hosting_spend",
                "Hosting spend",
                items=[item],
                columns=columns,
                summary=(
                    f"INR {float(hosting.get('spent_inr') or 0):.2f} of INR"
                    f" {float(hosting.get('budget_inr') or 0):.0f} ({hosting.get('state', '')})"
                ),
                warning=warning,
                source="lexbrief.hosting_costs via observability.health_snapshot",
            )

        sections.append(_guarded("hosting_spend", "Hosting spend", "lexbrief.hosting_costs", build_hosting_spend))

        # provider and connector health
        def build_providers_connectors() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            provider = snap_data.get("provider")
            connectors = snap_data.get("connectors")
            if provider is None and connectors is None:
                raise RuntimeError(snap.get("error") or "provider and connector areas unavailable")
            columns = [
                {"key": "name", "label": "Name"},
                {"key": "kind", "label": "Kind"},
                {"key": "state", "label": "State"},
                {"key": "detail", "label": "Detail"},
            ]
            items: list[dict[str, Any]] = []
            warning = ""
            summary_extra = ""
            if provider is not None:
                note = (
                    f"provider {provider.get('model_provider', '')};"
                    f" cloud_configured={provider.get('cloud_configured')};"
                    f" cloud_model={provider.get('cloud_model') or '-'};"
                    f" fx_inr_per_usd={provider.get('fx_inr_per_usd')}"
                )
                item = {
                    "id": "provider",
                    "title": f"Model provider: {provider.get('model_provider', '')}",
                    "name": "Model provider",
                    "kind": "provider",
                    "state": str(provider.get("model_provider") or ""),
                    "note": note,
                }
                item["detail"] = _detail_rows(item, columns)
                items.append(item)
            if connectors is not None:
                platforms = dict(connectors.get("platforms") or {})
                bad = []
                for name in sorted(platforms.keys()):
                    info = dict(platforms.get(name) or {})
                    status = str(info.get("status") or "")
                    if status in ("error", "permission_missing", "publishing_unavailable"):
                        bad.append(name)
                    item = {
                        "id": f"connector:{name}",
                        "title": name,
                        "name": name,
                        "kind": "connector",
                        "state": status,
                        "note": str(info.get("label") or status),
                    }
                    item["detail"] = _detail_rows(item, columns)
                    items.append(item)
                connected = list(connectors.get("connected") or [])
                summary_extra = f"connected: {', '.join(connected) or 'none'}; master_paused={connectors.get('master_paused')}"
                if bad:
                    warning = f"{len(bad)} connector(s) need attention: {', '.join(bad)}."
            else:
                summary_extra = "connectors unavailable"
            return _make_section(
                "providers_connectors",
                "Provider and connector health",
                items=items,
                columns=columns,
                summary=f"{len(items)} provider/connector row(s){'; ' + summary_extra if summary_extra else ''}",
                empty_message="No provider or connector state is recorded.",
                warning=warning,
                source="lexbrief.observability.health_snapshot (provider, connectors)",
            )

        sections.append(_guarded("providers_connectors", "Provider and connector health", "lexbrief.observability", build_providers_connectors))

        # incidents and notifications
        def build_incidents() -> dict[str, Any]:
            items: list[dict[str, Any]] = []
            problems: list[str] = []
            ok_sources = 0
            try:
                incidents.incident_summary(conn)
                for case in incidents.list_cases(conn, limit=50):
                    cid = str(case.get("incident_id") or "")
                    item = {
                        "id": f"incident:{cid}",
                        "kind": "incident",
                        "title": str(case.get("title") or cid),
                        "state": str(case.get("status") or ""),
                        "severity": str(case.get("severity") or ""),
                        "category": str(case.get("category") or ""),
                        "updated_at": str(case.get("updated_at") or case.get("created_at") or ""),
                    }
                    item["detail"] = [
                        {"label": "Kind", "value": "incident"},
                        {"label": "Incident", "value": cid},
                        {"label": "Category", "value": item["category"]},
                        {"label": "Severity", "value": item["severity"]},
                        {"label": "Status", "value": item["state"]},
                        {"label": "Updated", "value": item["updated_at"]},
                    ]
                    items.append(item)
                ok_sources += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"incidents: {_error_text(exc)}")
            try:
                path = notifications.pending_path(self.settings)
                if path.exists():
                    try:
                        body = path.read_text(encoding="utf-8", errors="replace")[:500]
                    except OSError:
                        body = ""
                    item = {
                        "id": "notifications:pending",
                        "kind": "notification",
                        "title": "Pending review notification is present",
                        "state": "pending",
                        "severity": "",
                        "category": "notification",
                        "updated_at": "",
                    }
                    item["detail"] = [
                        {"label": "Kind", "value": "notification"},
                        {"label": "File", "value": path.name},
                        {"label": "Text", "value": body},
                    ]
                    items.append(item)
                ok_sources += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"notifications: {_error_text(exc)}")
            if ok_sources == 0 and problems:
                raise RuntimeError("; ".join(problems))
            open_cases = [
                item for item in items
                if item["kind"] == "incident" and item["state"] not in ("resolved", "closed", "", "Resolved", "Closed")
            ]
            columns = [
                {"key": "kind", "label": "Kind"},
                {"key": "title", "label": "Incident or notification"},
                {"key": "state", "label": "Status"},
                {"key": "severity", "label": "Severity"},
                {"key": "category", "label": "Category"},
                {"key": "updated_at", "label": "Updated"},
            ]
            warning = ""
            if open_cases:
                warning = f"{len(open_cases)} incident case(s) are not resolved."
            elif problems:
                warning = "Some sources could not be read: " + "; ".join(problems)
            if problems and open_cases:
                warning += " Some sources could not be read: " + "; ".join(problems)
            return _make_section(
                "incidents_notifications",
                "Incidents and notifications",
                items=items,
                columns=columns,
                summary=f"{len(items)} incident/notification row(s)",
                empty_message="No incidents or pending notifications.",
                warning=warning,
                source="lexbrief.incidents + lexbrief.notifications",
            )

        sections.append(_guarded("incidents_notifications", "Incidents and notifications", "lexbrief.incidents", build_incidents))

        # health alerts and errors (from the R2 snapshot)
        def build_health_alerts() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            alerts = list(snap_data.get("alerts") or [])
            errors = list(snap_data.get("errors") or [])
            columns = [
                {"key": "level", "label": "Level"},
                {"key": "area", "label": "Area"},
                {"key": "message", "label": "Message"},
            ]
            items: list[dict[str, Any]] = []
            for index, alert in enumerate(alerts):
                level = str(alert.get("level") or "warn")
                item = {
                    "id": f"alert:{index}",
                    "kind": "alert",
                    "title": f"[{level}] {alert.get('area', 'health')}: {alert.get('message', '')}",
                    "state": level,
                    "level": level,
                    "area": str(alert.get("area") or ""),
                    "message": str(alert.get("message") or ""),
                }
                item["detail"] = _detail_rows(item, columns)
                items.append(item)
            for index, error in enumerate(errors):
                item = {
                    "id": f"health-error:{index}",
                    "kind": "error",
                    "title": f"[error] health: {error}",
                    "state": "error",
                    "level": "error",
                    "area": "health",
                    "message": str(error),
                }
                item["detail"] = _detail_rows(item, columns)
                items.append(item)
            critical = sum(1 for item in items if item["state"] == "critical")
            warning = f"{len(items)} alert(s): {critical} critical, {len(items) - critical} warning." if items else ""
            return _make_section(
                "health",
                "Health alerts and errors",
                items=items,
                columns=columns,
                summary=f"status {snap_data.get('status', 'unknown')}; {len(items)} alert(s); {len(errors)} area error(s)",
                empty_message="No health alerts.",
                warning=warning,
                source="lexbrief.observability.health_snapshot",
            )

        sections.append(_guarded("health", "Health alerts and errors", "lexbrief.observability", build_health_alerts))

        filters = [("kind", "Kind")] if any(s["id"] == "tasks" for s in sections) else []
        return self._finish(
            dest,
            sections,
            now,
            filters=filters,
            source="Autopilot Control Room: existing services via DesktopController",
        )

    # -- 2. Brand Studio -------------------------------------------------------

    def _brand(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["brand"]
        try:
            data = brand.get_brand(conn)
            data_error = ""
        except Exception as exc:  # noqa: BLE001
            data, data_error = None, _error_text(exc)
        if data_error:
            sections = [_make_section("brand", "Brand profile", state="error", error=data_error, summary="Could not be read.", source="lexbrief.studio.brand")]
        elif data is None:
            sections = [_make_section("profile", "Brand profile", empty_message="No brand profile is seeded yet.", source="lexbrief.studio.brand")]
        else:
            profile = dict(data.get("profile") or {})
            profile_columns = [
                {"key": "name", "label": "Name"},
                {"key": "tagline", "label": "Tagline"},
                {"key": "status", "label": "Status"},
            ]
            profile_item = {
                "id": str(profile.get("profile_id") or "profile"),
                "title": str(profile.get("name") or "Brand profile"),
                "state": str(profile.get("status") or ""),
                "name": str(profile.get("name") or ""),
                "tagline": str(profile.get("tagline") or ""),
                "status": str(profile.get("status") or ""),
                "detail": _detail_rows(profile, profile_columns),
                "actions": [],
            }
            sections = [
                _make_section("profile", "Brand profile", items=[profile_item], columns=profile_columns, source="lexbrief.studio.brand"),
                _rows_section(
                    "pillars", "Content pillars", data.get("pillars") or [],
                    id_keys=("pillar_id",), columns=[
                        {"key": "name", "label": "Pillar"},
                        {"key": "allocation_pct", "label": "Allocation %"},
                        {"key": "active", "label": "Active"},
                    ], source="lexbrief.studio.brand", empty_message="No pillars recorded.",
                ),
                _rows_section(
                    "rules", "Voice and editorial rules", data.get("rules") or [],
                    id_keys=("rule_id",), title_keys=("title", "name"), columns=[
                        {"key": "title", "label": "Rule"},
                        {"key": "kind", "label": "Kind"},
                        {"key": "mandatory", "label": "Mandatory"},
                        {"key": "active", "label": "Active"},
                    ], source="lexbrief.studio.brand", empty_message="No rules recorded.",
                ),
                _rows_section(
                    "audiences", "Audiences", data.get("audiences") or [],
                    id_keys=("segment_id",), title_keys=("name", "title"), columns=[
                        {"key": "name", "label": "Audience"},
                        {"key": "slug", "label": "Slug"},
                        {"key": "active", "label": "Active"},
                    ], source="lexbrief.studio.brand", empty_message="No audiences recorded.",
                ),
                _rows_section(
                    "series", "Series", data.get("series") or [],
                    id_keys=("series_id",), title_keys=("name", "title"), columns=[
                        {"key": "name", "label": "Series"},
                        {"key": "cadence", "label": "Cadence"},
                        {"key": "active", "label": "Active"},
                    ], source="lexbrief.studio.brand", empty_message="No series recorded.",
                ),
                _rows_section(
                    "templates", "Templates", data.get("templates") or [],
                    id_keys=("template_id",), title_keys=("name", "title"), columns=[
                        {"key": "name", "label": "Template"},
                        {"key": "kind", "label": "Kind"},
                        {"key": "format", "label": "Format"},
                        {"key": "active", "label": "Active"},
                    ], source="lexbrief.studio.brand", empty_message="No templates recorded.",
                ),
            ]
        return self._finish(dest, sections, now)

    # -- 3. News and Trend Intelligence ---------------------------------------

    def _news(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["news"]

        def topics() -> dict[str, Any]:
            rows = research.list_topics(conn, limit=100)
            columns = [
                {"key": "title", "label": "Topic"},
                {"key": "publisher", "label": "Publisher"},
                {"key": "pillar_slug", "label": "Pillar"},
                {"key": "status", "label": "Status"},
                {"key": "retrieved_at", "label": "Retrieved"},
            ]
            return _rows_section(
                "topics", "Topics", rows, id_keys=("topic_id",), columns=columns,
                source="lexbrief.studio.research.list_topics", empty_message="No research topics collected.",
            )

        def sources() -> dict[str, Any]:
            rows = research.list_sources(conn)
            columns = [
                {"key": "name", "label": "Source"},
                {"key": "kind", "label": "Kind"},
                {"key": "category", "label": "Category"},
                {"key": "active", "label": "Active"},
                {"key": "reliability", "label": "Reliability"},
            ]
            return _rows_section(
                "sources", "Research sources", rows, id_keys=("source_id",), columns=columns,
                source="lexbrief.studio.research.list_sources", empty_message="No research sources recorded.",
            )

        sections = [
            _guarded("topics", "Topics", "lexbrief.studio.research", topics),
            _guarded("sources", "Research sources", "lexbrief.studio.research", sources),
        ]
        return self._finish(dest, sections, now, filters=[("status", "Status"), ("pillar_slug", "Pillar")])

    # -- 4. Legal Intelligence -------------------------------------------------

    def _legal(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["legal"]

        def instruments() -> dict[str, Any]:
            rows = legal.list_instruments(conn)
            columns = [
                {"key": "title", "label": "Instrument"},
                {"key": "instrument_type", "label": "Type"},
                {"key": "lifecycle_state", "label": "Lifecycle"},
                {"key": "verification_status", "label": "Verification"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "instruments", "Legal instruments", rows, id_keys=("instrument_id",), columns=columns,
                source="lexbrief.legal.list_instruments", empty_message="No legal instruments recorded.",
            )

        def alerts() -> dict[str, Any]:
            rows = watchlists.list_alerts(conn, limit=100)
            columns = [
                {"key": "title", "label": "Alert"},
                {"key": "priority", "label": "Priority"},
                {"key": "status", "label": "Status"},
                {"key": "kind", "label": "Kind"},
                {"key": "created_at", "label": "Created"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                return {
                    "alert_id": row.get("alert_id", ""),
                    "title": row.get("title") or row.get("summary") or row.get("instrument_id") or row.get("alert_id", ""),
                    "priority": row.get("priority", ""),
                    "status": row.get("status", ""),
                    "kind": row.get("kind", ""),
                    "created_at": row.get("created_at", ""),
                }

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                alert_id = str(row.get("alert_id") or "")
                if not alert_id or str(row.get("status") or "") != "new":
                    return []
                return [_action("alert.acknowledge", label="Acknowledge", payload={"alert_id": alert_id})]

            return _rows_section(
                "alerts", "Legal alerts", rows, id_keys=("alert_id",),
                title_keys=("title", "summary", "instrument_id", "alert_id"),
                state_keys=("status",), columns=columns,
                source="lexbrief.watchlists.list_alerts",
                row_map=row_map, action_fn=action_fn,
                empty_message="No legal alerts recorded.",
            )

        def watchlist_list() -> dict[str, Any]:
            rows = watchlists.list_watchlists(conn)
            columns = [
                {"key": "name", "label": "Watchlist"},
                {"key": "active", "label": "Active"},
                {"key": "jurisdictions", "label": "Jurisdictions"},
                {"key": "streams", "label": "Streams"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "watchlists", "Watchlists", rows, id_keys=("watchlist_id",), columns=columns,
                source="lexbrief.watchlists.list_watchlists", empty_message="No watchlists recorded.",
            )

        sections = [
            _guarded("alerts", "Legal alerts", "lexbrief.watchlists", alerts),
            _guarded("instruments", "Legal instruments", "lexbrief.legal", instruments),
            _guarded("watchlists", "Watchlists", "lexbrief.watchlists", watchlist_list),
        ]
        return self._finish(dest, sections, now, filters=[("priority", "Priority"), ("status", "Status")])

    # -- 5. Research and Evidence ---------------------------------------------

    def _research(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["research"]

        def overview() -> dict[str, Any]:
            totals = evidence_ledger.ledger_totals(conn)
            by_status = evidence_ledger.EvidenceLedger(conn).counts()
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [
                {"id": "claims", "metric": "Claims", "value": str(totals.get("claims", 0))},
                {"id": "citations", "metric": "Citations", "value": str(totals.get("citations", 0))},
                {"id": "links", "metric": "Evidence links", "value": str(totals.get("links", 0))},
            ]
            for status, count in sorted(by_status.items()):
                rows.append({"id": f"status:{status}", "metric": f"Claims {status}", "value": str(count)})
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            return _make_section(
                "overview", "Evidence ledger totals", items=items, columns=columns,
                summary=f"{totals.get('claims', 0)} claim(s), {totals.get('citations', 0)} citation(s), {totals.get('links', 0)} link(s)",
                source="lexbrief.evidence.ledger",
            )

        def claims() -> dict[str, Any]:
            rows = evidence_ledger.EvidenceLedger(conn).claims_for()
            columns = [
                {"key": "text", "label": "Claim"},
                {"key": "kind", "label": "Kind"},
                {"key": "status", "label": "Status"},
                {"key": "confidence", "label": "Confidence"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "claims", "Claims", rows, id_keys=("claim_id",), title_keys=("text", "claim_id"),
                state_keys=("status",), columns=columns,
                source="lexbrief.evidence.ledger.EvidenceLedger.claims_for",
                empty_message="No claims in the evidence ledger.",
            )

        sections = [
            _guarded("overview", "Evidence ledger totals", "lexbrief.evidence.ledger", overview),
            _guarded("claims", "Claims", "lexbrief.evidence.ledger", claims),
        ]
        return self._finish(dest, sections, now, filters=[("status", "Status"), ("kind", "Kind")])

    # -- 6. Expert Knowledge / RAG --------------------------------------------

    def _knowledge(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["knowledge"]

        def stats() -> dict[str, Any]:
            data = knowledge.stats(conn)
            counts = dict(data.get("counts") or {})
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [{"id": "total", "metric": "Entries", "value": str(data.get("total", 0))}]
            for kind, count in sorted(counts.items()):
                rows.append({"id": f"kind:{kind}", "metric": f"Kind {kind}", "value": str(count)})
            rows.append({"id": "fts", "metric": "FTS index", "value": "available" if data.get("fts") else "unavailable"})
            rows.append({"id": "fts_rows", "metric": "FTS rows", "value": str(data.get("fts_rows", 0))})
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            warning = "" if data.get("fts") else "Full-text index is unavailable; search falls back to a plain listing."
            return _make_section(
                "stats", "Knowledge index", items=items, columns=columns,
                summary=f"{data.get('total', 0)} entry(ies); FTS {'available' if data.get('fts') else 'unavailable'}",
                warning=warning,
                source="lexbrief.studio.knowledge.stats",
            )

        def entries() -> dict[str, Any]:
            rows = knowledge.list_entries(conn, limit=100)
            columns = [
                {"key": "title", "label": "Entry"},
                {"key": "kind", "label": "Kind"},
                {"key": "classification", "label": "Classification"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "entries", "Knowledge entries", rows, id_keys=("entry_id",), columns=columns,
                source="lexbrief.studio.knowledge.list_entries",
                empty_message="No knowledge entries indexed.",
            )

        sections = [
            _guarded("stats", "Knowledge index", "lexbrief.studio.knowledge", stats),
            _guarded("entries", "Knowledge entries", "lexbrief.studio.knowledge", entries),
        ]
        return self._finish(dest, sections, now, filters=[("kind", "Kind"), ("classification", "Classification")])

    # -- 7. Editorial Studio ---------------------------------------------------

    def _editorial(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["editorial"]

        def campaign_rows() -> dict[str, Any]:
            rows = campaigns.list_campaigns(conn, limit=100)
            columns = [
                {"key": "title", "label": "Campaign"},
                {"key": "state", "label": "State"},
                {"key": "pillar_slug", "label": "Pillar"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "campaigns", "Campaigns", rows, id_keys=("campaign_id",), columns=columns,
                source="lexbrief.studio.campaigns.list_campaigns", empty_message="No campaigns recorded.",
            )

        def run_rows() -> dict[str, Any]:
            rows = newsroom.list_runs(conn, limit=10)
            columns = [
                {"key": "run", "label": "Run"},
                {"key": "status", "label": "Status"},
                {"key": "stages", "label": "Stages"},
                {"key": "created_at", "label": "Created"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                stages = list(row.get("stages") or [])
                done = sum(1 for stage in stages if str(stage.get("status")) == "done")
                return {
                    "run_id": row.get("run_id", ""),
                    "run": f"{row.get('kind') or 'run'} {row.get('run_id') or ''}".strip(),
                    "status": row.get("status", ""),
                    "stages": f"{done}/{len(stages)} done",
                    "created_at": row.get("created_at", ""),
                }

            return _rows_section(
                "runs", "Newsroom runs", rows, id_keys=("run_id",),
                title_keys=("run", "run_id"), state_keys=("status",), columns=columns,
                source="lexbrief.studio.newsroom.list_runs", row_map=row_map,
                empty_message="No newsroom runs recorded.",
            )

        def script_rows() -> dict[str, Any]:
            rows = scripts.list_scripts(conn, limit=100)
            columns = [
                {"key": "title", "label": "Script"},
                {"key": "format", "label": "Format"},
                {"key": "state", "label": "State"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "scripts", "Scripts", rows, id_keys=("item_id",), title_keys=("title", "headline", "item_id"),
                state_keys=("state", "status"), columns=columns,
                source="lexbrief.studio.scripts.list_scripts", empty_message="No scripts recorded.",
            )

        sections = [
            _guarded("campaigns", "Campaigns", "lexbrief.studio.campaigns", campaign_rows),
            _guarded("runs", "Newsroom runs", "lexbrief.studio.newsroom", run_rows),
            _guarded("scripts", "Scripts", "lexbrief.studio.scripts", script_rows),
        ]
        return self._finish(dest, sections, now, filters=[("state", "State")])

    # -- 8. Website Management -------------------------------------------------

    def _website(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["website"]

        def pages() -> dict[str, Any]:
            rows = website.list_pages(conn)
            columns = [
                {"key": "title", "label": "Page"},
                {"key": "page_type", "label": "Type"},
                {"key": "slug", "label": "Slug"},
                {"key": "status", "label": "Status"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "pages", "Site pages", rows, id_keys=("page_id",), columns=columns,
                source="lexbrief.website.list_pages", empty_message="No website pages recorded.",
            )

        def deploys() -> dict[str, Any]:
            rows = website.list_deploys(conn)
            columns = [
                {"key": "deploy_id", "label": "Deploy"},
                {"key": "environment", "label": "Environment"},
                {"key": "status", "label": "Status"},
                {"key": "file_count", "label": "Files"},
                {"key": "created_at", "label": "Created"},
            ]
            return _rows_section(
                "deploys", "Site deploys", rows, id_keys=("deploy_id",), title_keys=("deploy_id", "title"),
                state_keys=("status",), columns=columns,
                source="lexbrief.website.list_deploys", empty_message="No site deploys recorded.",
            )

        sections = [
            _guarded("pages", "Site pages", "lexbrief.website", pages),
            _guarded("deploys", "Site deploys", "lexbrief.website", deploys),
        ]
        return self._finish(dest, sections, now, filters=[("status", "Status")])

    # -- 9. SEO and Search Console --------------------------------------------

    def _seo(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["seo"]

        def records() -> dict[str, Any]:
            rows = seo_studio.stored_rows(conn, limit=100)
            columns = [
                {"key": "title_tag", "label": "Title tag"},
                {"key": "slug", "label": "Slug"},
                {"key": "score", "label": "Score"},
                {"key": "measured_with", "label": "Measured with"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "records", "SEO records", rows, id_keys=("item_id",), title_keys=("title_tag", "slug", "item_id"),
                state_keys=("measured_with",), columns=columns,
                source="lexbrief.seo.studio.stored_rows", empty_message="No SEO records stored.",
            )

        def missing() -> dict[str, Any]:
            rows = seo_studio.items_without_record(conn)
            columns = [
                {"key": "title", "label": "Item"},
                {"key": "item_id", "label": "Item id"},
                {"key": "state", "label": "State"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                if isinstance(row, Mapping):
                    ident = str(row.get("item_id") or row.get("id") or "")
                    return {
                        "item_id": ident,
                        "title": str(row.get("title") or ident),
                        "state": "missing",
                    }
                return {"item_id": str(row), "title": str(row), "state": "missing"}

            return _rows_section(
                "missing", "Items without an SEO record", rows, id_keys=("item_id",),
                columns=columns, state_keys=("state",),
                source="lexbrief.seo.studio.items_without_record", row_map=row_map,
                empty_message="Every content item has an SEO record.",
            )

        sections = [
            _guarded("records", "SEO records", "lexbrief.seo.studio", records),
            _guarded("missing", "Items without an SEO record", "lexbrief.seo.studio", missing),
        ]
        return self._finish(dest, sections, now, filters=[("measured_with", "Measured with")])

    # -- 10-14. Channel studios ------------------------------------------------

    def _channel(
        self,
        destination_id: str,
        platforms: tuple[str, ...],
        now_dt: datetime,
        now: str,
        *,
        with_video: bool = False,
    ) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID[destination_id]

        def capabilities() -> dict[str, Any]:
            matrix = publishing.capability_matrix(conn, refresh=False)
            info_by_name = dict(matrix.get("platforms") or {})
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "status", "label": "Status"},
                {"key": "account", "label": "Account"},
                {"key": "missing_scopes", "label": "Missing scopes"},
                {"key": "reasons", "label": "Why"},
            ]
            items: list[dict[str, Any]] = []
            bad: list[str] = []
            for name in platforms:
                info = dict(info_by_name.get(name) or {})
                status_key = str(info.get("status") or "not_configured")
                if status_key in ("error", "permission_missing", "publishing_unavailable"):
                    bad.append(name)
                item = {
                    "id": name,
                    "title": str(info.get("label") or name),
                    "platform": str(info.get("label") or name),
                    "status": str(info.get("status_label") or status_key),
                    "account": str(info.get("account_name") or ""),
                    "missing_scopes": ", ".join(str(scope) for scope in (info.get("missing_scopes") or [])),
                    "reasons": "; ".join(str(reason) for reason in (info.get("reasons") or [])),
                    "state": status_key,
                }
                item["detail"] = _detail_rows(item, columns) + [
                    {"label": "Adapter implemented", "value": "yes" if info.get("adapter_implemented") else "no"},
                    {"label": "Adapter note", "value": str(info.get("adapter_note") or "")},
                ]
                items.append(item)
            warning = f"{len(bad)} channel(s) need attention: {', '.join(bad)}." if bad else ""
            return _make_section(
                "channels",
                "Channel readiness",
                items=items,
                columns=columns,
                summary=f"{len(items)} channel(s); " + ", ".join(item["status"] for item in items),
                warning=warning,
                source="lexbrief.studio.publishing.capability_matrix",
            )

        def accounts() -> dict[str, Any]:
            rows: list[dict[str, Any]] = []
            for name in platforms:
                rows.extend(publishing.list_accounts(conn, platform=name))
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "account_name", "label": "Account"},
                {"key": "status", "label": "Status"},
                {"key": "external_account_id", "label": "External id"},
                {"key": "updated_at", "label": "Updated"},
            ]
            return _rows_section(
                "accounts", "Accounts", rows, id_keys=("account_id",), title_keys=("account_name", "account_id"),
                state_keys=("status",), columns=columns,
                source="lexbrief.studio.publishing.list_accounts", empty_message="No accounts registered for this channel.",
            )

        def publications() -> dict[str, Any]:
            rows: list[dict[str, Any]] = []
            for name in platforms:
                rows.extend(publishing.list_publications(conn, platform=name, limit=100))
            columns = [
                {"key": "platform_label", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "state", "label": "State"},
                {"key": "schedule_display", "label": "Scheduled"},
                {"key": "verified", "label": "Verified"},
            ]
            return _rows_section(
                "publications", "Publications", rows, id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"), state_keys=("state",),
                columns=columns,
                source="lexbrief.studio.publishing.list_publications",
                row_map=lambda row: {
                    "publication_id": row.get("publication_id", ""),
                    "platform_label": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "state": row.get("state", ""),
                    "schedule_display": row.get("schedule_display") or row.get("schedule_at", ""),
                    "verified": "yes" if row.get("verified") else "no",
                },
                empty_message="No publications recorded for this channel.",
            )

        def upcoming() -> dict[str, Any]:
            rows = [
                row for row in publishing.upcoming_publications(conn, now=now, limit=50)
                if str(row.get("platform") or "") in platforms
            ]
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "schedule_display", "label": "Scheduled"},
                {"key": "state", "label": "State"},
            ]

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                pid = str(row.get("publication_id") or "")
                if not pid or str(row.get("state") or "") not in ("ready", "scheduled", "failed", "needs_correction"):
                    return []
                return [_action("publication.cancel", label="Cancel publication", payload={"publication_id": pid})]

            return _rows_section(
                "upcoming", "Upcoming publications", rows, id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"), state_keys=("state",),
                columns=columns,
                source="lexbrief.studio.publishing.upcoming_publications",
                row_map=lambda row: {
                    "publication_id": row.get("publication_id", ""),
                    "platform": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "schedule_display": row.get("schedule_display") or row.get("schedule_at", ""),
                    "state": row.get("state", ""),
                },
                action_fn=action_fn,
                empty_message="Nothing scheduled ahead for this channel.",
            )

        sections = [
            _guarded("channels", "Channel readiness", "lexbrief.studio.publishing", capabilities),
            _guarded("accounts", "Accounts", "lexbrief.studio.publishing", accounts),
            _guarded("upcoming", "Upcoming publications", "lexbrief.studio.publishing", upcoming),
            _guarded("publications", "Publications", "lexbrief.studio.publishing", publications),
        ]

        if with_video:
            def projects() -> dict[str, Any]:
                rows = video_studio.list_projects(conn, limit=100)
                columns = [
                    {"key": "title", "label": "Project"},
                    {"key": "template", "label": "Template"},
                    {"key": "status", "label": "Status"},
                    {"key": "render_state", "label": "Render state"},
                    {"key": "updated_at", "label": "Updated"},
                ]
                return _rows_section(
                    "video_projects", "Video projects", rows, id_keys=("project_id",), title_keys=("title", "item_id", "project_id"),
                    state_keys=("status",), columns=columns,
                    source="lexbrief.video.studio.list_projects", empty_message="No video projects recorded.",
                )

            sections.append(_guarded("video_projects", "Video projects", "lexbrief.video.studio", projects))

        return self._finish(dest, sections, now, filters=[("state", "State"), ("platform", "Channel")])

    # -- 15. Publishing Calendar and Queue ------------------------------------

    def _calendar(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["calendar"]

        def upcoming() -> dict[str, Any]:
            rows = publishing.upcoming_publications(conn, now=now, limit=50)
            columns = [
                {"key": "platform", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "schedule_display", "label": "Scheduled"},
                {"key": "state", "label": "State"},
            ]

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                pid = str(row.get("publication_id") or "")
                if not pid or str(row.get("state") or "") not in ("ready", "scheduled", "failed", "needs_correction"):
                    return []
                return [_action("publication.cancel", label="Cancel publication", payload={"publication_id": pid})]

            return _rows_section(
                "upcoming", "Upcoming publications", rows, id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"), state_keys=("state",),
                columns=columns,
                source="lexbrief.studio.publishing.upcoming_publications",
                row_map=lambda row: {
                    "publication_id": row.get("publication_id", ""),
                    "platform": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "schedule_display": row.get("schedule_display") or row.get("schedule_at", ""),
                    "state": row.get("state", ""),
                },
                action_fn=action_fn,
                empty_message="Nothing is scheduled ahead.",
            )

        def recorded() -> dict[str, Any]:
            rows = publishing.list_publications(conn, limit=100)
            columns = [
                {"key": "platform_label", "label": "Channel"},
                {"key": "title", "label": "Publication"},
                {"key": "state", "label": "State"},
                {"key": "schedule_display", "label": "Scheduled"},
                {"key": "verified", "label": "Verified"},
                {"key": "updated_at", "label": "Updated"},
            ]
            counts = publishing.publication_counts(conn)
            warning = ""
            failed = int(counts.get("failed") or 0)
            needs = int(counts.get("needs_correction") or 0)
            if failed or needs:
                warning = f"{failed} failed and {needs} needing correction publication(s)."
            return _rows_section(
                "publications", "Recorded publications", rows, id_keys=("publication_id",),
                title_keys=("title", "campaign_id", "publication_id"), state_keys=("state",),
                columns=columns,
                source="lexbrief.studio.publishing.list_publications",
                row_map=lambda row: {
                    "publication_id": row.get("publication_id", ""),
                    "platform_label": row.get("platform_label") or row.get("platform", ""),
                    "title": row.get("title") or row.get("campaign_id") or row.get("publication_id", ""),
                    "state": row.get("state", ""),
                    "schedule_display": row.get("schedule_display") or row.get("schedule_at", ""),
                    "verified": "yes" if row.get("verified") else "no",
                    "updated_at": row.get("updated_at", ""),
                },
                warning=warning,
                empty_message="No publication records yet.",
            )

        def schedule_rows() -> dict[str, Any]:
            rows = schedules.list_schedules(conn, actor="owner", limit=100)
            columns = [
                {"key": "name", "label": "Schedule"},
                {"key": "task", "label": "Task"},
                {"key": "next_run_at", "label": "Next run"},
                {"key": "enabled", "label": "Enabled"},
                {"key": "last_outcome", "label": "Last outcome"},
            ]

            def row_map(row: Mapping[str, Any]) -> Mapping[str, Any]:
                last = dict(row.get("last_occurrence") or {})
                return {
                    "schedule_id": row.get("schedule_id", ""),
                    "name": row.get("name") or row.get("schedule_id", ""),
                    "task": row.get("task", ""),
                    "next_run_at": row.get("next_run_at", ""),
                    "enabled": "yes" if row.get("enabled") else "no",
                    "last_outcome": last.get("outcome", ""),
                }

            def action_fn(row: Mapping[str, Any], mapped: Mapping[str, Any]) -> list[dict[str, Any]]:
                sid = str(row.get("schedule_id") or "")
                if not sid:
                    return []
                enabled = bool(row.get("enabled"))
                return [
                    _action(
                        "schedule.toggle",
                        label="Disable schedule" if enabled else "Enable schedule",
                        payload={"schedule_id": sid, "enabled": not enabled},
                    )
                ]

            return _rows_section(
                "schedules", "Schedules", rows, id_keys=("schedule_id",),
                title_keys=("name", "schedule_id"), state_keys=("status",),
                columns=columns, source="lexbrief.studio.schedules.list_schedules",
                row_map=row_map, action_fn=action_fn,
                empty_message="No schedules recorded.",
            )

        sections = [
            _guarded("upcoming", "Upcoming publications", "lexbrief.studio.publishing", upcoming),
            _guarded("schedules", "Schedules", "lexbrief.studio.schedules", schedule_rows),
            _guarded("publications", "Recorded publications", "lexbrief.studio.publishing", recorded),
        ]
        return self._finish(dest, sections, now, filters=[("state", "State"), ("platform", "Channel")])

    # -- 16. Analytics and ML Studio ------------------------------------------

    def _analytics(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["analytics"]

        def recommendations() -> dict[str, Any]:
            rows = analytics_review.list_recommendations(conn)
            columns = [
                {"key": "rule_key", "label": "Rule"},
                {"key": "subject", "label": "Subject"},
                {"key": "status", "label": "Status"},
                {"key": "metric", "label": "Metric"},
                {"key": "sample_size", "label": "Sample"},
                {"key": "explanation", "label": "Explanation"},
            ]
            return _rows_section(
                "recommendations", "Recommendations", rows, id_keys=("recommendation_id",),
                title_keys=("rule_key", "recommendation_id"), state_keys=("status",),
                columns=columns, source="lexbrief.analytics.review.list_recommendations",
                row_map=lambda row: {
                    "recommendation_id": row.get("recommendation_id", ""),
                    "rule_key": row.get("rule_key", ""),
                    "subject": f"{row.get('subject_type', '')}:{row.get('subject_key', '')}".strip(":"),
                    "status": row.get("status", ""),
                    "metric": row.get("metric", ""),
                    "sample_size": row.get("sample_size", ""),
                    "explanation": _text(row.get("explanation") or "", 160),
                },
                empty_message="No recommendations recorded.",
            )

        def models() -> dict[str, Any]:
            rows = analytics_ml.list_models(conn)
            columns = [
                {"key": "model_key", "label": "Model"},
                {"key": "version", "label": "Version"},
                {"key": "target", "label": "Target"},
                {"key": "status", "label": "Status"},
                {"key": "sample_size", "label": "Sample"},
            ]
            return _rows_section(
                "models", "ML models", rows, id_keys=("model_id",), title_keys=("model_key", "model_id"),
                state_keys=("status",), columns=columns, source="lexbrief.analytics.ml.list_models",
                empty_message="No ML models recorded.",
            )

        def predictions() -> dict[str, Any]:
            rows = analytics_ml.list_predictions(conn, limit=100)
            columns = [
                {"key": "prediction_type", "label": "Type"},
                {"key": "subject_id", "label": "Subject"},
                {"key": "model_key", "label": "Model"},
                {"key": "model_version", "label": "Version"},
                {"key": "confidence", "label": "Confidence"},
                {"key": "predicted_at", "label": "Predicted at"},
            ]
            return _rows_section(
                "predictions", "Predictions", rows, id_keys=("prediction_id",),
                title_keys=("subject_id", "prediction_id"), state_keys=("prediction_type",),
                columns=columns, source="lexbrief.analytics.ml.list_predictions",
                empty_message="No predictions recorded.",
            )

        def visibility() -> dict[str, Any]:
            rows = analytics_visibility.list_visibility_events(conn, limit=100)
            columns = [
                {"key": "kind", "label": "Kind"},
                {"key": "surface", "label": "Surface"},
                {"key": "provider", "label": "Provider"},
                {"key": "occurred_at", "label": "Occurred at"},
                {"key": "attribution_status", "label": "Attribution"},
            ]
            return _rows_section(
                "visibility", "AI visibility events", rows, id_keys=("measurement_id",),
                title_keys=("kind", "measurement_id"), state_keys=("kind",),
                columns=columns, source="lexbrief.analytics.visibility.list_visibility_events",
                empty_message="No AI visibility events recorded.",
            )

        def events() -> dict[str, Any]:
            rows = analytics_events.list_events(conn, limit=100)
            columns = [
                {"key": "event_type", "label": "Event"},
                {"key": "occurred_at", "label": "Occurred at"},
                {"key": "content_id", "label": "Content"},
                {"key": "channel", "label": "Channel"},
            ]
            return _rows_section(
                "events", "Analytics events", rows, id_keys=("event_id",),
                title_keys=("event_type", "event_id"), state_keys=("event_type",),
                columns=columns, source="lexbrief.analytics.events.list_events",
                empty_message="No analytics events recorded.",
            )

        sections = [
            _guarded("recommendations", "Recommendations", "lexbrief.analytics.review", recommendations),
            _guarded("models", "ML models", "lexbrief.analytics.ml", models),
            _guarded("predictions", "Predictions", "lexbrief.analytics.ml", predictions),
            _guarded("visibility", "AI visibility events", "lexbrief.analytics.visibility", visibility),
            _guarded("events", "Analytics events", "lexbrief.analytics.events", events),
        ]
        return self._finish(dest, sections, now, filters=[("status", "Status"), ("kind", "Kind")])

    # -- 17. API, Cost, Security and System Health ----------------------------

    def _system(self, now_dt: datetime, now: str) -> dict[str, Any]:
        conn = self.conn
        dest = _DEST_BY_ID["system"]
        snap = self._snapshot(now)

        def health() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            alerts = list(snap_data.get("alerts") or [])
            errors = list(snap_data.get("errors") or [])
            columns = [
                {"key": "level", "label": "Level"},
                {"key": "area", "label": "Area"},
                {"key": "message", "label": "Message"},
            ]
            rows = [
                {"id": f"alert:{index}", "level": alert.get("level", ""), "area": alert.get("area", ""), "message": alert.get("message", "")}
                for index, alert in enumerate(alerts)
            ]
            rows.extend(
                {"id": f"error:{index}", "level": "error", "area": "health", "message": str(error)}
                for index, error in enumerate(errors)
            )
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("message",), state_keys=("level",), columns=columns)
            critical = sum(1 for alert in alerts if alert.get("level") == "critical")
            warning = "" if not alerts and not errors else f"{len(alerts)} alert(s) ({critical} critical); {len(errors)} area error(s)."
            return _make_section(
                "health", "System health", items=items, columns=columns,
                summary=f"status {snap_data.get('status', 'unknown')}; {len(alerts)} alert(s); {len(errors)} error(s)",
                empty_message="No health alerts.",
                warning=warning,
                source="lexbrief.observability.health_snapshot",
            )

        def queue() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            queue_view = snap_data.get("queue")
            if queue_view is None:
                raise RuntimeError(snap.get("error") or "queue area unavailable")
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [
                {"id": "total", "metric": "Total jobs", "value": queue_view.get("total", 0)},
                {"id": "open", "metric": "Open jobs", "value": queue_view.get("open", 0)},
                {"id": "due_now", "metric": "Due now", "value": queue_view.get("due_now", 0)},
                {"id": "stalled_leases", "metric": "Stalled leases", "value": queue_view.get("stalled_leases", 0)},
                {"id": "oldest_open_at", "metric": "Oldest open at", "value": queue_view.get("oldest_open_at", "")},
                {"id": "oldest_open_age_seconds", "metric": "Oldest open age (s)", "value": queue_view.get("oldest_open_age_seconds", "")},
            ]
            for status, count in sorted(dict(queue_view.get("by_status") or {}).items()):
                rows.append({"id": f"status:{status}", "metric": f"Status {status}", "value": count})
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            return _make_section(
                "queue", "Job queue", items=items, columns=columns,
                summary=f"{queue_view.get('open', 0)} open of {queue_view.get('total', 0)}; {queue_view.get('stalled_leases', 0)} stalled lease(s)",
                source="lexbrief.observability.health_snapshot (queue)",
            )

        def workers() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            workers_view = snap_data.get("workers")
            if workers_view is None:
                raise RuntimeError(snap.get("error") or "workers area unavailable")
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [
                {"id": "count", "metric": "Registered workers", "value": workers_view.get("count", 0)},
                {"id": "alive", "metric": "Alive workers", "value": workers_view.get("alive", 0)},
                {"id": "stale", "metric": "Stale workers", "value": ", ".join(str(w) for w in (workers_view.get("stale") or []))},
            ]
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            return _make_section(
                "workers", "Workers", items=items, columns=columns,
                summary=f"{workers_view.get('alive', 0)} alive of {workers_view.get('count', 0)} registered",
                source="lexbrief.observability.health_snapshot (workers)",
            )

        def cost() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            cost_view = snap_data.get("cost") or {}
            api = dict(cost_view.get("api") or {})
            hosting = dict(cost_view.get("hosting") or {})
            if not api and not hosting:
                raise RuntimeError(snap.get("error") or "cost area unavailable")
            columns = [
                {"key": "kind", "label": "Kind"},
                {"key": "month", "label": "Month"},
                {"key": "spent_inr", "label": "Spent (INR)"},
                {"key": "budget_inr", "label": "Budget (INR)"},
                {"key": "state", "label": "State"},
            ]
            rows = []
            if api:
                rows.append({
                    "id": "api",
                    "kind": "AI API",
                    "month": api.get("month", ""),
                    "spent_inr": api.get("inr", 0.0),
                    "budget_inr": api.get("budget_inr", budget.BUDGET_INR),
                    "state": api.get("state", ""),
                })
            if hosting:
                rows.append({
                    "id": "hosting",
                    "kind": "Hosting",
                    "month": hosting.get("month", ""),
                    "spent_inr": hosting.get("spent_inr", 0.0),
                    "budget_inr": hosting.get("budget_inr", budget.HOSTING_INR),
                    "state": hosting.get("state", ""),
                })
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("kind",), state_keys=("state",), columns=columns)
            warning = ""
            if str(api.get("state") or "") in (budget.WARN, budget.REFUSE):
                warning = f"AI API spend state is {api.get('state')}."
            if hosting.get("over_budget"):
                warning = (warning + " " if warning else "") + str(hosting.get("warning") or "Hosting spend is over budget.")
            return _make_section(
                "cost", "Cost", items=items, columns=columns,
                summary=(
                    f"AI INR {float(api.get('inr') or 0):.2f} of {float(api.get('budget_inr') or budget.BUDGET_INR):.0f}"
                    f" ({api.get('state', 'unknown')}); hosting INR {float(hosting.get('spent_inr') or 0):.2f}"
                    f" of {float(hosting.get('budget_inr') or budget.HOSTING_INR):.0f} ({hosting.get('state', 'unknown')})"
                ),
                warning=warning,
                source="lexbrief.budget + lexbrief.hosting_costs via observability",
            )

        def security() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            security_view = snap_data.get("security")
            if security_view is None:
                raise RuntimeError(snap.get("error") or "security area unavailable")
            secret_counts = dict(security_view.get("secret_counts") or {})
            offsite_view = dict(security_view.get("offsite") or {})
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [
                {"id": "deploy_mode", "metric": "Deploy mode", "value": security_view.get("deploy_mode", "")},
                {"id": "secret_backend", "metric": "Secret backend", "value": security_view.get("secret_backend", "")},
                {"id": "cloud_ready", "metric": "Cloud secret backend ready", "value": "yes" if security_view.get("cloud_ready") else "no"},
                {"id": "secrets_active", "metric": "Active secret references", "value": secret_counts.get("active", 0)},
                {"id": "secrets_unresolved", "metric": "Unresolved secret references", "value": secret_counts.get("unresolved", 0)},
                {"id": "offsite_configured", "metric": "Off-disk backup configured", "value": "yes" if offsite_view.get("configured") else "no"},
                {"id": "offsite_copies", "metric": "Off-disk backup copies", "value": offsite_view.get("copies", 0)},
                {"id": "offsite_last_ok", "metric": "Last off-disk backup ok", "value": "yes" if offsite_view.get("last_ok") else "no"},
                {"id": "offsite_last_at", "metric": "Last off-disk backup at", "value": offsite_view.get("last_at", "")},
            ]
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            warning = ""
            if secret_counts.get("unresolved"):
                warning = f"{secret_counts.get('unresolved')} secret reference(s) do not resolve."
            elif not offsite_view.get("configured"):
                warning = str(offsite_view.get("note") or "Off-disk backups are not configured.")
            return _make_section(
                "security", "Security and backups", items=items, columns=columns,
                summary=(
                    f"secret backend {security_view.get('secret_backend', '')};"
                    f" off-disk backups {'configured' if offsite_view.get('configured') else 'not configured'}"
                ),
                warning=warning,
                source="lexbrief.observability.health_snapshot (security)",
            )

        def provider() -> dict[str, Any]:
            snap_data = _snap_data(snap)
            provider_view = snap_data.get("provider")
            if provider_view is None:
                raise RuntimeError(snap.get("error") or "provider area unavailable")
            columns = [
                {"key": "metric", "label": "Metric"},
                {"key": "value", "label": "Value"},
            ]
            rows = [
                {"id": "model_provider", "metric": "Model provider", "value": provider_view.get("model_provider", "")},
                {"id": "cloud_model", "metric": "Cloud model", "value": provider_view.get("cloud_model", "")},
                {"id": "cloud_base_url", "metric": "Cloud base URL", "value": provider_view.get("cloud_base_url", "")},
                {"id": "cloud_configured", "metric": "Cloud configured", "value": "yes" if provider_view.get("cloud_configured") else "no"},
                {"id": "ollama_base_url", "metric": "Local Ollama URL", "value": provider_view.get("ollama_base_url", "")},
                {"id": "fx_inr_per_usd", "metric": "FX INR per USD", "value": provider_view.get("fx_inr_per_usd", 0.0)},
            ]
            items = _items_from_rows(rows, id_keys=("id",), title_keys=("metric",), columns=columns)
            return _make_section(
                "provider", "Model provider", items=items, columns=columns,
                summary=f"provider {provider_view.get('model_provider', '')}; cloud configured {'yes' if provider_view.get('cloud_configured') else 'no'}",
                source="lexbrief.observability.health_snapshot (provider)",
            )

        def audit_trail() -> dict[str, Any]:
            rows = audit.recent(conn, limit=50)
            columns = [
                {"key": "created_at", "label": "At"},
                {"key": "actor", "label": "Actor"},
                {"key": "action", "label": "Action"},
                {"key": "entity_type", "label": "Entity"},
                {"key": "entity_id", "label": "Entity id"},
                {"key": "source", "label": "Source"},
            ]
            items = _items_from_rows(rows, id_keys=("audit_id",), title_keys=("action",), state_keys=("source",), columns=columns)
            warning = ""
            try:
                chain = audit.verify_chain(conn)
                if isinstance(chain, Mapping) and chain.get("valid") is False:
                    warning = "The audit hash chain did not verify."
            except Exception as exc:  # noqa: BLE001
                warning = f"Audit chain check failed: {_error_text(exc)}"
            return _make_section(
                "audit", "Recent audit trail", items=items, columns=columns,
                summary=f"{len(items)} most recent audit entr(y/ies)",
                empty_message="No audit entries recorded.",
                warning=warning,
                source="lexbrief.studio.audit.recent",
            )

        sections = [
            _guarded("health", "System health", "lexbrief.observability", health),
            _guarded("queue", "Job queue", "lexbrief.observability", queue),
            _guarded("workers", "Workers", "lexbrief.observability", workers),
            _guarded("cost", "Cost", "lexbrief.budget", cost),
            _guarded("security", "Security and backups", "lexbrief.observability", security),
            _guarded("provider", "Model provider", "lexbrief.observability", provider),
            _guarded("audit", "Recent audit trail", "lexbrief.studio.audit", audit_trail),
        ]
        return self._finish(dest, sections, now, filters=[("action", "Action")])

    # -- actions ---------------------------------------------------------------

    def perform_action(
        self,
        action_id: str,
        payload: Mapping[str, Any] | None = None,
        *,
        reason: str = "",
    ) -> dict[str, Any]:
        """Run one owner action through the service that owns the rule, then audit it.

        Returns ``{ok, action, message, error, audit_action, data}``; a refused or failed
        service call comes back as ``ok=False`` with the exception text, never as a crash.
        """
        data = dict(payload or {})
        reason_text = str(data.get("reason") or reason or "").strip()
        with self._lock:
            try:
                if action_id not in ACTION_SPECS:
                    raise ValueError(f"unknown action: {action_id!r}")
                data, entity_type, entity_id = self._dispatch_action(action_id, data, reason_text)
            except Exception as exc:  # noqa: BLE001 - the window shows the refusal
                label = ACTION_SPECS.get(action_id, {}).get("label", action_id)
                return {
                    "ok": False,
                    "action": action_id,
                    "message": f"{label} failed: {exc}",
                    "error": _error_text(exc),
                    "audit_action": "",
                    "data": {},
                }
            audit_action = f"desktop.{action_id}"
            audit_id = ""
            audit_warning = ""
            try:
                entry = audit.record(
                    self.conn,
                    audit_action,
                    actor=self.actor,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    detail={
                        "action": action_id,
                        "entity": {"type": entity_type, "id": entity_id},
                        "reason": reason_text[:400],
                        "surface": "desktop",
                    },
                    source="desktop",
                )
                audit_id = str((entry or {}).get("audit_id") or "")
            except Exception as exc:  # noqa: BLE001
                audit_warning = f" audit write failed: {_error_text(exc)}"
            label = ACTION_SPECS[action_id]["label"]
            message = f"{label} done." + (f" Audit {audit_id}." if audit_id else "") + audit_warning
            result = {
                "ok": True,
                "action": action_id,
                "message": message,
                "error": "",
                "audit_action": audit_action,
                "audit_id": audit_id,
                "data": data,
            }
            return result

    def _dispatch_action(
        self,
        action_id: str,
        payload: dict[str, Any],
        reason: str,
    ) -> tuple[dict[str, Any], str, str]:
        conn = self.conn
        actor = self.actor
        if action_id == "emergency.pause":
            state = publishing.pause_control(conn, actor=actor, reason=reason, platform="")
            return {"paused": bool(state.get("paused"))}, "publish_control", "master"
        if action_id == "emergency.resume":
            state = publishing.resume_control(conn, actor=actor, reason=reason, platform="")
            return {"paused": bool(state.get("paused"))}, "publish_control", "master"
        if action_id in ("channel.pause", "channel.resume"):
            platform = str(payload.get("platform") or "").strip().lower()
            if platform not in publishing.PLATFORMS:
                raise ValueError(f"unknown channel {platform!r}; expected one of {', '.join(publishing.PLATFORMS)}")
            if action_id == "channel.pause":
                state = publishing.pause_control(conn, actor=actor, reason=reason, platform=platform)
            else:
                state = publishing.resume_control(conn, actor=actor, reason=reason, platform=platform)
            entry = dict((state.get("platforms") or {}).get(platform) or {})
            return {
                "platform": platform,
                "paused": bool(entry.get("paused")),
                "blocked": bool(entry.get("blocked")),
            }, "publish_control", platform
        if action_id == "job.cancel":
            job_id = str(payload.get("job_id") or "").strip()
            if not job_id:
                raise ValueError("job.cancel needs a job_id")
            store = JobStore(conn)
            job = store.get(job_id)
            if job is None:
                raise ValueError(f"no job {job_id}")
            status = str(job.get("status") or "")
            if status not in OPEN_STATUSES:
                raise ValueError(f"job {job_id} is {status or 'unknown'} and cannot be cancelled")
            store.cancel(job_id, reason=reason or "cancelled by the owner")
            after = store.get(job_id) or {}
            return {"job_id": job_id, "status": str(after.get("status") or "cancelled")}, "job", job_id
        if action_id == "alert.acknowledge":
            alert_id = str(payload.get("alert_id") or "").strip()
            if not alert_id:
                raise ValueError("alert.acknowledge needs an alert_id")
            updated = watchlists.acknowledge_alert(
                conn, alert_id, status="acknowledged", now=self._now_iso(), actor=actor
            )
            return {"alert_id": alert_id, "status": str((updated or {}).get("status") or "acknowledged")}, "legal_alert", alert_id
        if action_id == "publication.cancel":
            publication_id = str(payload.get("publication_id") or "").strip()
            if not publication_id:
                raise ValueError("publication.cancel needs a publication_id")
            updated = publishing.cancel_publication(
                conn,
                publication_id,
                actor=actor,
                reason=reason or "cancelled from the desktop control centre",
            )
            return {"publication_id": publication_id, "state": str((updated or {}).get("state") or "cancelled")}, "publication", publication_id
        if action_id == "schedule.toggle":
            schedule_id = str(payload.get("schedule_id") or "").strip()
            if not schedule_id:
                raise ValueError("schedule.toggle needs a schedule_id")
            if "enabled" not in payload:
                raise ValueError("schedule.toggle needs enabled=true or enabled=false")
            enabled = bool(payload.get("enabled"))
            updated = schedules.set_enabled(
                conn, schedule_id, enabled=enabled, actor=actor, now=self._now_iso()
            )
            return {"schedule_id": schedule_id, "enabled": enabled, "status": str((updated or {}).get("status") or "")}, "schedule", schedule_id
        raise ValueError(f"unhandled action: {action_id!r}")
