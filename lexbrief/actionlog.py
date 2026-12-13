"""Append-only audit log for publishing, social and admin actions.

One JSON object per line under ``data/logs/actions.jsonl`` so the admin panel can
show what happened, when, from where and with which result. The log never stores
passwords, session tokens or TOTP codes.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief.config import Settings


def _path(settings: Settings) -> Path:
    return (settings.logs_root / "actions.jsonl").resolve()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append_action(
    settings: Settings,
    action: str,
    *,
    actor: str = "cli",
    brief_id: str = "",
    event_id: str = "",
    status: str = "",
    detail: str = "",
    remote_addr: str = "",
    **extra: Any,
) -> Path:
    """Append one audit record and return the log path."""
    path = _path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "ts": _now(),
        "action": action,
        "actor": actor,
        "brief_id": brief_id,
        "event_id": event_id,
        "status": status,
        "detail": detail,
        "remote_addr": remote_addr,
    }
    for key, value in extra.items():
        if value is not None:
            record[key] = value
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def read_actions(settings: Settings, limit: int = 100) -> list[dict[str, Any]]:
    """Return the newest records first."""
    path = _path(settings)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
        if len(records) >= max(1, int(limit)):
            break
    return records
