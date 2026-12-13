"""Polite, request-only news scrapers for LexBrief.

No browser engine is required: discovery is RSS/Atom first and listing HTML
second, and article pages are fetched with ``requests``. That keeps a run inside
the memory budget of the 8 GB target laptop.
"""

from __future__ import annotations

from lexbrief.scraper.base import DiscoveredItem, SourceSpec

__all__ = ["DiscoveredItem", "SourceSpec"]
