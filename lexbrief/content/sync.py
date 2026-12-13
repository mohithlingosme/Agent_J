"""Keep content items in step with the briefs the pipeline is already writing.

Without this module the lifecycle is a museum: correct, tested, and describing nothing that
happens tomorrow. With it, a brief generated at 06:00 by the scheduled run appears as an
item with a version and a state, and an approval or a publication moves it.

The one rule that shapes the code is this: **a content-sync failure must never lose or
break a brief.** :func:`sync_brief` is called from :class:`~lexbrief.storage.repo.Repository`
inside a ``try`` that swallows only this module's exceptions and returns a note, because the
brief row is already committed by then and the pipeline has a job to finish. An item that is
one write behind is recoverable (run ``content.py backfill``); a brief that failed to save
because a new table misbehaved is not. So this module degrades and reports, never throws
into the pipeline.

What "in step" means, concretely:

* a brief nobody has looked at is an item in ``drafting`` (or ``failed``, if generation
  errored) — never ``verified``, because nobody verified anything;
* the same text does not create a second version. ``upsert_brief`` can be called twice for
  one event, and a sync that appended versions on every call would fill the table with
  duplicates;
* when the text really has changed, the old version stays and a new one is appended, which
  is the whole reason versions exist;
* an outcome is followed through the gate that produced it. ``approve_brief`` publishes a
  brief without writing an intermediate state anywhere, and the machine will not move a
  ``drafting`` item straight to ``published``. So the mirror asks :func:`lifecycle.route` for
  the forward path and records ``drafting → approval → published`` — the gate a publication
  proves, never a stage it cannot see. That route is capped at one intermediate state for
  exactly that reason;
* a state the lifecycle will not allow is *reported*, not forced. If a brief reads as
  published while its item is still in ``idea``, there is no honest route, and the sync says
  so rather than inventing an edge.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.content import lifecycle
from lexbrief.content.backfill import source_article_ids, state_for_brief
from lexbrief.content.items import KIND_BRIEF, ContentError, ContentStore, as_list

_BRIEF_SQL = """
    SELECT b.brief_id, b.event_id, b.headline, b.lead, b.what_happened, b.body,
           b.why_it_matters, b.key_points_json, b.caveats_json, b.model,
           b.prompt_version, b.status, b.review_status, b.publish_status, b.created_at,
           e.domain
    FROM briefs b
    LEFT JOIN events e ON e.event_id = b.event_id
    WHERE b.brief_id = ?
"""


def _text_signature(row: dict[str, Any]) -> tuple[str, ...]:
    """The fields that make a version *this* version. Timestamps are not part of it.

    Deliberately excludes ``review_status``, ``publish_status`` and ``model``: a review
    changes where an item stands, not what it says, and must not manufacture a second draft.

    The JSON columns are parsed and re-serialised rather than compared as text, because the
    brief row holds whatever spacing the generator happened to use while the version row
    holds normalised text. Compared raw, the same list would look different forever and every
    sync would append a version.
    """
    return (
        str(row.get("headline") or ""),
        str(row.get("lead") or ""),
        str(row.get("what_happened") or ""),
        str(row.get("body") or ""),
        str(row.get("why_it_matters") or ""),
        _dump(as_list(row.get("key_points_json"))),
        _dump(as_list(row.get("caveats_json"))),
    )


def _dump(value: Any) -> str:
    """Serialise a list the way :meth:`ContentStore.add_version` stores it."""
    return json.dumps(value if isinstance(value, list) else [], ensure_ascii=False)


def sync_brief(
    conn: sqlite3.Connection,
    brief_id: str,
    *,
    actor: str = "pipeline",
    reason: str = "",
) -> dict[str, Any]:
    """Make the content item for ``brief_id`` match the brief row, right now.

    Returns a small report rather than raising, so the caller can log what happened without a
    content problem becoming a pipeline failure:

    ``created``      an item appeared that did not exist before
    ``version``      the version the item points at when the sync finishes
    ``new_version``  that number, or ``0`` if this pass appended nothing
    ``moved``        the state actually changed
    ``hops``         the intermediate states written to get there, when the brief describes an
                     outcome whose direct edge the machine refuses (``drafting → published``
                     becomes ``drafting → approval → published``)
    ``locked``       the item is locked, so nothing editorial was written to it
    ``note``         anything a human should know: an unclassifiable combination, a move the
                     lifecycle refused, or a lock the pipeline chose not to override
    """
    raw = conn.execute(_BRIEF_SQL, (brief_id,)).fetchone()
    if raw is None:
        return {"brief_id": brief_id, "found": False, "note": "no such brief"}
    row = dict(raw)
    notes: list[str] = []
    report: dict[str, Any] = {
        "brief_id": brief_id,
        "found": True,
        "item_id": "",
        "created": False,
        # ``version`` is the version the item points at when the sync finishes; ``new_version``
        # is 0 unless this pass appended one. Keeping them apart is what lets the CLI say
        # "2 version(s) written" instead of counting every item it merely looked at.
        "version": 0,
        "new_version": 0,
        "state": "",
        "moved": False,
        "hops": [],
        "locked": False,
        "note": "",
        "notes": notes,
    }
    state = state_for_brief(row)
    if not state:
        notes.append(
            f"no lifecycle state for publish_status={row.get('publish_status')!r} "
            f"review_status={row.get('review_status')!r} status={row.get('status')!r}"
        )
        report["note"] = "; ".join(notes)
        return report
    report["state"] = state

    store = ContentStore(conn)
    event_id = str(row.get("event_id") or "")
    item = store.by_brief(brief_id) or (store.by_event(event_id) if event_id else None)

    if item is None:
        created = store.create(
            kind=KIND_BRIEF,
            domain=str(row.get("domain") or ""),
            title=str(row.get("headline") or ""),
            event_id=event_id,
            brief_id=brief_id,
            state=state,
            created_at=str(row.get("created_at") or ""),
            reason=reason or f"synced from brief {brief_id}",
            actor=actor,
        )
        report["item_id"] = str(created["item_id"])
        report["created"] = True
        report["new_version"] = store.add_version(
            str(created["item_id"]),
            **_version_fields(row, conn),
            author="agent",
            model=str(row.get("model") or ""),
            prompt_version=str(row.get("prompt_version") or ""),
        )
        report["version"] = report["new_version"]
        report["note"] = "; ".join(notes)
        return report

    item_id = str(item["item_id"])
    report["item_id"] = item_id
    report["version"] = int(item.get("current_version") or 0)
    state_now = str(item.get("state") or "")
    report["state"] = state_now
    report["locked"] = bool(int(item.get("locked") or 0))

    # An item discovered through its event can still be missing the brief that now exists for
    # it. Filling that link costs nothing and is what makes export able to find the item.
    if not str(item.get("brief_id") or ""):
        store.link_brief(item_id, brief_id)
        notes.append(f"linked brief {brief_id}")

    current = store.current_version(item_id)
    if current is not None:
        report["version"] = int(current.get("version") or 0)
    if current is None or _text_signature(row) != _version_signature(current):
        if report["locked"]:
            # A lock is the owner saying "do not touch this", and the pipeline does not get to
            # overrule that because its own text happened to differ.
            notes.append(
                f"no version written: item is locked (brief text "
                f"{'differs' if current is not None else 'not stored yet'})"
            )
        else:
            # A committed item still resists, exactly as it does for a human: force is passed
            # only when the lifecycle says this content is already public-facing, and it
            # arrives with a reason, because "force needs a reason" is not negotiable.
            protected = lifecycle.is_protected(state_now)
            report["new_version"] = store.add_version(
                item_id,
                **_version_fields(row, conn),
                author="agent",
                model=str(row.get("model") or ""),
                prompt_version=str(row.get("prompt_version") or ""),
                force=protected,
                reason=(reason or "brief text changed after the item was committed")
                if protected
                else reason,
            )
            report["version"] = report["new_version"]

    if state_now != state:
        if report["locked"]:
            notes.append(f"state left at {state_now}: item is locked")
        else:
            try:
                moved = store.transition(
                    item_id,
                    state,
                    reason=reason or f"brief now reads as {state}",
                    actor=actor,
                )
                report["moved"] = bool(moved["changed"])
                report["state"] = state
            except lifecycle.IllegalTransition as exc:
                # The brief describes an outcome, not the edges crossed to reach it, and
                # publishing is the case that shows: ``approve_brief`` sets
                # ``publish_status='published'``, and ``drafting → published`` is refused by the
                # machine on purpose. Leaving the item in ``drafting`` behind a published brief
                # would be the false record — publication is only possible after the owner's
                # gate — so the mirror walks the route :func:`lifecycle.route` vouches for and
                # writes the gate it can prove. Anything past that is still reported, not forced.
                steps = lifecycle.route(state_now, state)
                if steps is None:
                    notes.append(f"state left at {state_now}: {exc}")
                    report["state"] = state_now
                else:
                    _walk(store, item_id, steps, final=state, reason=reason, actor=actor)
                    if str(store.get(item_id)["state"]) == state:
                        report["moved"] = True
                        report["state"] = state
                        report["hops"] = steps
                        notes.append(
                            f"recorded {' → '.join([state_now] + steps)}:"
                            f" the brief says {state}, which implies the gate"
                        )
                    else:
                        notes.append(f"state left at {store.get(item_id)['state']}")

    report["note"] = "; ".join(notes)
    return report


def _walk(
    store: ContentStore,
    item_id: str,
    steps: list[str],
    *,
    final: str,
    reason: str,
    actor: str,
) -> None:
    """Perform each hop of a route the lifecycle already vouched for.

    Stops at the first refusal and leaves the item where that refusal put it, so a half-walked
    route is a real history rather than an optimistic one. Every reason is written per hop,
    because "state → published" alone would not explain to a reader next month why an
    ``approval`` row exists that nobody clicked.
    """
    for hop in steps:
        try:
            store.transition(item_id, hop, reason=_hop_reason(hop, final, reason=reason), actor=actor)
        except (lifecycle.IllegalTransition, ContentError):
            return


def _hop_reason(hop: str, final: str, *, reason: str) -> str:
    """Why this particular hop is being written, in words a later reader can act on."""
    if hop == final:
        return reason or f"brief now reads as {final}"
    return (
        f"recorded on the way to {final}: {lifecycle.meaning(hop).rstrip(',.')}, and a brief"
        f" that reads as {final} could not have got there without it"
    )


def _version_signature(version: dict[str, Any]) -> tuple[str, ...]:
    """The same tuple as :func:`_text_signature`, read back from a stored version.

    ``ContentStore.current_version`` hands the JSON columns back as parsed lists, so this
    funnels them through the identical normalisation the brief row gets. Compared any other
    way, an unchanged brief would look like a rewrite on every pass and the version table
    would quietly fill up with duplicates.
    """
    return _text_signature(
        {
            "headline": version.get("headline"),
            "lead": version.get("lead"),
            "what_happened": version.get("what_happened"),
            "body": version.get("body"),
            "why_it_matters": version.get("why_it_matters"),
            "key_points_json": version.get("key_points"),
            "caveats_json": version.get("caveats"),
        }
    )


def _version_fields(row: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """The brief's own editorial text, plus the articles actually linked to its event.

    ``source_article_ids`` comes from ``event_sources`` rather than from ``source_count``,
    so a version points at rows that exist instead of at a number the generator believed.
    """
    fields: dict[str, Any] = {
        "headline": str(row.get("headline") or ""),
        "lead": str(row.get("lead") or ""),
        "what_happened": str(row.get("what_happened") or ""),
        "body": str(row.get("body") or ""),
        "why_it_matters": str(row.get("why_it_matters") or ""),
        "key_points_json": row.get("key_points_json"),
        "caveats_json": row.get("caveats_json"),
    }
    if conn is not None:
        fields["source_article_ids_json"] = source_article_ids(
            conn, str(row.get("event_id") or "")
        )
    return fields


def retire_item(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    reason: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Record that the brief behind an item is gone, without touching the item's content.

    :func:`sync_brief` cannot do this job: it starts by reading the ``briefs`` row, and after
    a rejection there isn't one. So the caller passes the item id it captured before the
    DELETE, and this turns the row's disappearance into the state it actually means.

    Which state depends on whether the world already saw the piece. Not yet out → ``rejected``
    ("the owner said no"). Already out → ``archived``, because a brief that was published stays
    published no matter what happens to the local row, and moving it to ``rejected`` would be
    a false record — this lifecycle has no edge for that precisely so it cannot be claimed.
    """
    store = ContentStore(conn)
    item = store.get(item_id)
    if item is None:
        return {"item_id": item_id, "moved": False, "state": "", "note": "no such item"}
    current = str(item.get("state") or "")
    explanation = reason.strip() or "brief row permanently deleted"
    if lifecycle.is_terminal(current):
        # Already rejected, cancelled or archived: the deletion changes nothing worth writing,
        # and a second terminal move would be fabricated history.
        return {"item_id": item_id, "moved": False, "state": current, "note": ""}
    was_public = current in {lifecycle.PUBLISHED, lifecycle.ANALYSING, lifecycle.SCHEDULED}
    target = lifecycle.ARCHIVED if was_public else lifecycle.REJECTED
    explanation = (
        f"{explanation}; kept as {target} because the piece had already been published"
        if was_public
        else explanation
    )
    try:
        moved = store.transition(item_id, target, reason=explanation, actor=actor)
    except lifecycle.IllegalTransition as exc:
        return {
            "item_id": item_id,
            "moved": False,
            "state": current,
            "note": f"could not retire cleanly: {exc}",
        }
    return {
        "item_id": item_id,
        "moved": bool(moved["changed"]),
        "state": target,
        "from": current,
        "note": "",
    }


def preview_sync(conn: sqlite3.Connection, brief_id: str, *, reason: str = "") -> dict[str, Any]:
    """What :func:`sync_brief` would do to this brief, decided without writing anything.

    Exists so ``content.py sync --dry-run`` can be run against a database somebody is using
    and be read as a truthful plan rather than a guess. The logic is deliberately the same
    comparisons :func:`sync_brief` makes — same signature helpers, same lifecycle checks — so
    a plan and its execution cannot drift apart into two different rules.
    """
    raw = conn.execute(_BRIEF_SQL, (brief_id,)).fetchone()
    plan: dict[str, Any] = {
        "brief_id": brief_id,
        "found": raw is not None,
        "item_id": "",
        "state": "",
        "actions": [],
        "blocked": [],
        "note": "",
    }
    if raw is None:
        plan["note"] = "no such brief"
        return plan
    row = dict(raw)
    state = state_for_brief(row)
    plan["state"] = state
    if not state:
        plan["blocked"].append("unclassifiable: no lifecycle state for these brief columns")
        return plan

    store = ContentStore(conn)
    event_id = str(row.get("event_id") or "")
    item = store.by_brief(brief_id) or (store.by_event(event_id) if event_id else None)
    if item is None:
        plan["actions"].append(f"create item in {state}")
        plan["actions"].append("add version 1")
        return plan

    item_id = str(item["item_id"])
    plan["item_id"] = item_id
    current_state = str(item.get("state") or "")
    locked = bool(int(item.get("locked") or 0))
    if not str(item.get("brief_id") or ""):
        plan["actions"].append(f"link brief {brief_id}")

    current = store.current_version(item_id)
    latest = int(current.get("version") or 0) if current else 0
    if current is None or _text_signature(row) != _version_signature(current):
        if locked:
            plan["blocked"].append("version not written: item is locked")
        elif lifecycle.is_protected(current_state):
            plan["actions"].append(f"force version {latest + 1} over {current_state}")
        else:
            plan["actions"].append(f"add version {latest + 1}")

    if current_state != state:
        if locked:
            plan["blocked"].append(f"state stays {current_state}: item is locked")
        else:
            # The same reason text sync_brief would record, so a move the preview allows is a
            # move the run will actually perform. A stand-in string here would make a reason
            # look sufficient in the plan and empty in the database.
            move_reason = reason or f"brief now reads as {state}"
            try:
                lifecycle.check(current_state, state, reason=move_reason)
            except lifecycle.IllegalTransition:
                steps = lifecycle.route(current_state, state)
                if steps is None:
                    plan["blocked"].append(
                        f"state stays {current_state}: {current_state} → {state} is illegal"
                    )
                else:
                    # Named hop by hop, because the plan is read by a person deciding whether to
                    # run it. "move drafting → published" would hide the approval row that gets
                    # written, which is the one part of this they would want to know about.
                    plan["actions"].append(
                        f"move {' → '.join([current_state] + steps)}"
                        f" (records {', '.join(steps[:-1])} as the gate {state} implies)"
                    )
            else:
                plan["actions"].append(f"move {current_state} → {state}")
    if not plan["actions"] and not plan["blocked"]:
        plan["actions"].append("nothing: item already matches the brief")
    return plan


def unlinked_brief_ids(conn: sqlite3.Connection) -> list[str]:
    """Brief ids with no content item standing for them, oldest first.

    Matching is on ``brief_id`` *or* ``event_id``, because an item created by hand for a story
    and a brief later generated for the same event are one piece of content, not two.
    """
    rows = conn.execute(
        """
        SELECT b.brief_id FROM briefs b
         WHERE NOT EXISTS (
             SELECT 1 FROM content_items c
              WHERE c.brief_id = b.brief_id
                 OR (c.event_id = b.event_id AND COALESCE(b.event_id, '') <> '')
         )
         ORDER BY b.created_at
        """
    ).fetchall()
    return [str(row["brief_id"]) for row in rows]


def sync_missing_briefs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Sync every brief that has no content item yet, oldest first.

    A narrow repair loop for ``sync_brief``: if the pipeline ever wrote a brief while the
    content tables were unavailable, this brings the items up to date without a full
    backfill. It reports per brief rather than raising, because the reason a sync failed once
    is usually the reason it fails again.
    """
    return [sync_brief(conn, brief_id) for brief_id in unlinked_brief_ids(conn)]
