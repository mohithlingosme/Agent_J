"""One-line run log shared by the pipeline and the AI stage."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from lexbrief.config import Settings


def append_log(settings: Settings, stage: str, message: str) -> Path:
    """Append one UTF-8 line under ``data/logs/<stage>.log`` and return the path."""
    path = (settings.logs_root / f"{stage}.log").resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} {message}\n")
    return path
