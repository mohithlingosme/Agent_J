"""Content items, immutable versions and the lifecycle that connects them.

Phase 2's editorial spine. Four modules, no model call, no network, no dependencies
beyond the standard library:

* :mod:`lexbrief.content.lifecycle` — the seventeen states and the only allowed edges
  between them. Pure functions; nothing here reads or writes a database.
* :mod:`lexbrief.content.items` — :class:`~lexbrief.content.items.ContentStore`, the only
  way to create an item, append a version or move a state. Versions are insert-only and
  committed content resists being rewritten.
* :mod:`lexbrief.content.backfill` — an explicit, idempotent pass that gives the briefs
  already in the database their items, reading only columns that already record decisions.
* :mod:`lexbrief.content.sync` — the mirror the pipeline calls: a brief written, reviewed,
  published or deleted moves its item, and a sync that cannot keep up reports instead of
  breaking the brief.
* :mod:`lexbrief.content.profiles` — the house style as a row: the budget ranges the brief prompt
  prints, the owner's name on any change that makes them live, and no path that rewrites stored
  content.

This package stores and refuses. It never decides what a good story is, never promotes
content because a row looks tidy, and never publishes anything: ``approval`` is a state an
item can *enter*, and only the owner can say it should.
"""

from __future__ import annotations

from lexbrief.content import lifecycle, sync
from lexbrief.content.backfill import backfill_from_briefs, brief_link_gaps, state_for_brief
from lexbrief.content.items import (
    KINDS,
    ContentError,
    ContentStore,
    item_id_for,
    slugify,
    summarise,
)

__all__ = [
    "KINDS",
    "ContentError",
    "ContentStore",
    "backfill_from_briefs",
    "brief_link_gaps",
    "item_id_for",
    "lifecycle",
    "slugify",
    "state_for_brief",
    "summarise",
    "sync",
]
