"""Turn the briefs that already exist into content items — without touching a brief.

The 34 briefs in the live database were written before ``content_items`` existed. They are
real content with real history, and the lifecycle is useless if it starts from zero, so this
module gives every one of them an item, a first version holding exactly the text already
stored, and a state derived from the columns that actually record what happened to it.

What this module will not do:

* **Change a brief.** It reads ``briefs``, ``events`` and ``event_sources`` and writes only
  ``content_items``, ``content_versions`` and ``content_states``. No UPDATE, no DELETE, no
  rewording, no "improving" a headline while we're in there.
* **Invent a state.** The mapping in :data:`STATE_FROM_BRIEF` reads the columns that carry
  the pipeline's own decisions. A brief nobody has reviewed becomes ``drafting``, not
  ``verified`` — nothing here promotes content because it looks tidy.
* **Run itself.** :func:`backfill_from_briefs` is called explicitly, by a CLI command or by
  a person. ``connect()`` must never rewrite content as a side effect of opening a file.
* **Duplicate on a second run.** Item ids are derived from ``brief_id``/``event_id``, and an
  existing item is returned rather than re-made, so running this twice is the same as
  running it once. That matters because the first run happens against a database someone is
  actively using.

The published briefs are the interesting case. Two are ``publish_status='published'`` while
still ``review_status='draft'`` — the deploy path set one column and not the other. Rather
than quietly reconciling them, the backfill takes ``published`` (the stronger, externally
visible fact) and records the disagreement in the state history where somebody will see it.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from lexbrief.content import lifecycle
from lexbrief.content.items import KIND_BRIEF, ContentStore, item_id_for

#: ``(publish_status, review_status, generation status)`` → lifecycle state.
#:
#: Ordered by what the outside world already knows. Publication is irreversible and
#: externally visible, so it outranks everything. A rejection is the owner's final word.
#: Only then does the generation outcome matter.
STATE_FROM_BRIEF: dict[tuple[str, str, str], str] = {
    ("published", "draft", "ok"): lifecycle.PUBLISHED,
    ("published", "approved", "ok"): lifecycle.PUBLISHED,
    ("published", "rejected", "ok"): lifecycle.PUBLISHED,
    ("pending", "approved", "ok"): lifecycle.APPROVAL,
    ("rejected", "rejected", "ok"): lifecycle.REJECTED,
    ("pending", "rejected", "ok"): lifecycle.REJECTED,
    ("pending", "draft", "ok"): lifecycle.DRAFTING,
    ("pending", "draft", "error"): lifecycle.FAILED,
    ("pending", "draft", ""): lifecycle.DRAFTING,
}

#: Where a brief genuinely cannot be classified. Guessing here would put fiction in the
#: editorial record, so the row is reported instead.
UNCLASSIFIED = "unclassified"


def state_for_brief(row: sqlite3.Row | dict[str, Any]) -> str:
    """The lifecycle state a brief's own columns describe, or ``""`` if they contradict.

    Falls back to reading the three columns independently before giving up, because a new
    ``publish_status`` value should be reported as unclassified rather than silently mapped
    onto whatever the tuple happens to hit first.
    """
    data = dict(row)
    key = (
        str(data.get("publish_status") or ""),
        str(data.get("review_status") or ""),
        str(data.get("status") or ""),
    )
    if key in STATE_FROM_BRIEF:
        return STATE_FROM_BRIEF[key]
    publish, review, generation = key
    if publish == lifecycle.PUBLISHED:
        return lifecycle.PUBLISHED
    if review == "rejected" or publish == "rejected":
        return lifecycle.REJECTED
    if review == "approved":
        return lifecycle.APPROVAL
    if generation == "error":
        return lifecycle.FAILED
    return ""


def source_article_ids(conn: sqlite3.Connection, event_id: str) -> list[str]:
    """The event's real articles, from ``event_sources`` — never from ``source_count``.

    The count is what the generator believed; this table is what was actually linked. When
    they disagree the ids win, because the item needs to point at rows that exist.
    """
    if not event_id:
        return []
    rows = conn.execute(
        "SELECT article_id FROM event_sources WHERE event_id = ? ORDER BY article_id",
        (event_id,),
    ).fetchall()
    return [str(row[0]) for row in rows if row[0]]


#: Back-compat alias; the name above is what callers should use.
_source_article_ids = source_article_ids


def backfill_from_briefs(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    limit: int = 0,
) -> dict[str, Any]:
    """Create one item and one version per existing brief. Returns an honest report.

    With ``dry_run`` nothing is written and the report says exactly what *would* be created,
    which is how this is checked against the live database before it touches it.
    """
    store = ContentStore(conn)
    sql = """
        SELECT b.brief_id, b.event_id, b.headline, b.lead, b.what_happened, b.body,
               b.why_it_matters, b.key_points_json, b.caveats_json, b.word_count,
               b.model, b.prompt_version, b.status, b.review_status,
               b.publish_status, b.created_at, e.domain
        FROM briefs b
        LEFT JOIN events e ON e.event_id = b.event_id
        ORDER BY b.created_at, b.brief_id
    """
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    rows = conn.execute(sql).fetchall()

    report: dict[str, Any] = {
        "briefs_seen": len(rows),
        "items_created": 0,
        "versions_created": 0,
        "already_present": 0,
        "unlinked": 0,
        "by_state": {},
        "notes": [],
        "dry_run": dry_run,
    }

    for raw in rows:
        row = dict(raw)
        brief_id = str(row.get("brief_id") or "")
        event_id = str(row.get("event_id") or "")
        state = state_for_brief(row)
        if not state:
            report["unlinked"] += 1
            report["notes"].append(
                f"{brief_id}: no state for publish_status="
                f"{row.get('publish_status')!r} review_status="
                f"{row.get('review_status')!r} status={row.get('status')!r}"
            )
            continue
        # The existence check runs in both modes. A dry run that counted an already-backfilled
        # brief as "would create" would be a report whose numbers change depending on whether it
        # is a report — and --dry-run exists to be read before the real pass.
        existing = store.by_brief(brief_id) or (
            store.by_event(event_id) if event_id else None
        )
        if existing is not None:
            report["already_present"] += 1
            if not dry_run and not existing.get("brief_id") and brief_id:
                store.link_brief(str(existing["item_id"]), brief_id)
            report["by_state"][state] = report["by_state"].get(state, 0) + 1
            continue
        if not dry_run:
            assert store is not None
            item = store.create(
                kind=KIND_BRIEF,
                domain=str(row.get("domain") or ""),
                title=str(row.get("headline") or ""),
                event_id=event_id,
                brief_id=brief_id,
                state=state,
                created_at=str(row.get("created_at") or ""),
                reason=(
                    f"backfilled from brief {brief_id} "
                    f"(publish_status={row.get('publish_status')}, "
                    f"review_status={row.get('review_status')}, "
                    f"status={row.get('status')})"
                ),
                actor="backfill",
            )
            item_id = str(item["item_id"])
            store.add_version(
                item_id,
                headline=str(row.get("headline") or ""),
                lead=str(row.get("lead") or ""),
                what_happened=str(row.get("what_happened") or ""),
                body=str(row.get("body") or ""),
                why_it_matters=str(row.get("why_it_matters") or ""),
                key_points_json=row.get("key_points_json"),
                caveats_json=row.get("caveats_json"),
                source_article_ids_json=_source_article_ids(conn, event_id),
                author="agent",
                model=str(row.get("model") or ""),
                prompt_version=str(row.get("prompt_version") or ""),
                # Content that is already committed needs force to receive a version, and
                # this is the one legitimate case: the text is not new, it is being carried
                # over. The reason is stored, so the history explains itself.
                force=lifecycle.is_protected(state),
                reason="initial version carried over from the brief table"
                if lifecycle.is_protected(state)
                else "",
            )
            report["items_created"] += 1
            report["versions_created"] += 1
        else:
            report["items_created"] += 1
            report["versions_created"] += 1

        report["by_state"][state] = report["by_state"].get(state, 0) + 1

    if not dry_run:
        report["state_totals"] = store.counts() if store else {}
    return report


def brief_link_gaps(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Briefs whose item says a different story from the brief row itself.

    Reported, never repaired. The two live published briefs are ``publish_status=
    'published'`` while still ``review_status='draft'`` — the deploy path set one column and
    not the other — and that inconsistency is an owner decision about the record, not
    something a backfill should quietly normalise away.
    """
    gaps: list[dict[str, Any]] = []
    rows = conn.execute(
        """
        SELECT b.brief_id, b.publish_status, b.review_status, c.item_id, c.state
        FROM briefs b
        LEFT JOIN content_items c ON c.brief_id = b.brief_id
        """
    ).fetchall()
    for raw in rows:
        row = dict(raw)
        publish = str(row.get("publish_status") or "")
        review = str(row.get("review_status") or "")
        state = str(row.get("state") or "")
        if not row.get("item_id"):
            gaps.append(
                {
                    "brief_id": row["brief_id"],
                    "kind": "no_item",
                    "detail": "brief exists but no content item points at it",
                }
            )
            continue
        if publish == lifecycle.PUBLISHED and state not in {
            lifecycle.PUBLISHED,
            lifecycle.ANALYSING,
            lifecycle.CORRECTION_REQUIRED,
            lifecycle.ARCHIVED,
        }:
            gaps.append(
                {
                    "brief_id": row["brief_id"],
                    "kind": "state_behind_publish",
                    "detail": f"brief is published but item state is {state}",
                }
            )
        if review == "draft" and publish == lifecycle.PUBLISHED:
            gaps.append(
                {
                    "brief_id": row["brief_id"],
                    "kind": "approved_flag_missing",
                    "detail": (
                        "item was deployed while review_status is still 'draft'; "
                        "the record does not say who approved it"
                    ),
                }
            )
    return gaps
