"""SQLite persistence for processed articles, events and briefs."""

from __future__ import annotations

from lexbrief.storage.repo import Repository, connect, utc_now

__all__ = ["Repository", "connect", "utc_now"]
