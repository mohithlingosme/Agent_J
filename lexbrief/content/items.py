"""Content items, their immutable versions, and the recorded movement between states.

Three rules shape this whole module, and each one exists because the alternative has a
name — data loss.

* **A version is never edited.** ``content_versions`` rows are only ever inserted, and
  there is deliberately no method here that updates or deletes one. The pointer that moves
  is ``content_items.current_version``. If the owner rewrote a lede at 20:30, the 20:10
  lede still exists.
* **A move needs the lifecycle's permission, and sometimes a reason.** Everything that
  changes ``content_items.state`` goes through :func:`lexbrief.content.lifecycle.check`,
  which refuses an illegal edge and refuses a rejection, cancellation or approval with an
  empty explanation. The refused attempt is not written: history records moves that
  happened, not things someone tried.
* **Committed content resists.** An item in :data:`~lexbrief.content.lifecycle.PROTECTED`
  (awaiting approval, scheduled, published, being analysed) or flagged ``locked`` refuses a
  new version unless the caller passes ``force=True`` **and** a ``reason``. That is the
  standing rule "approved articles must never be silently overwritten" turned into a
  function signature: there is no way to do it quietly, because the parameter that lets you
  do it is called ``force`` and it will not accept an empty reason.
* **The first version is not an overwrite.** A protected item with no stored text yet still
  accepts version 1 without being forced, because there is nothing to clobber — this is what
  lets the pipeline mirror a brief that was published before its item existed. A ``locked``
  item refuses even that, because a lock is an instruction about the row, not about the
  difference between two texts.

Nothing in here calls a model, touches the network or decides what good journalism is. It
stores what happened to a piece of content and refuses to forget.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any, Iterable

from lexbrief.content import lifecycle
from lexbrief.sysinfo import utc_now

#: The editorial fields a version can carry. Anything not listed here cannot be stored as
#: content, which keeps a stray model key from silently becoming part of the record.
VERSION_FIELDS: tuple[str, ...] = (
    "headline",
    "lead",
    "what_happened",
    "body",
    "why_it_matters",
)

#: Fields stored as JSON text. Normalised on write so a version never holds ``None`` where
#: a list is expected, which is the kind of thing that breaks a reader six months later.
VERSION_LIST_FIELDS: tuple[str, ...] = (
    "key_points_json",
    "caveats_json",
    "source_article_ids_json",
)

KIND_BRIEF = "brief"
KINDS: tuple[str, ...] = (
    KIND_BRIEF,
    "explainer",
    "analysis",
    "interview",
    "newsletter",
    "video_script",
    "social_thread",
)


class ContentError(Exception):
    """Anything this module refuses: unknown item, illegal move, unforced overwrite."""


def slugify(title: str, *, limit: int = 60) -> str:
    """A stable, filename-safe slug. Deterministic, so backfill twice gives one result.

    Titles are news headlines: they carry commas, colons, en-dashes, ₹ and the occasional
    quote, and none of those belong in a path. Everything that is not a letter or digit
    collapses to a single hyphen. A title with nothing usable in it yields ``""`` — slug is
    not unique-indexed, so an empty one is merely unhelpful rather than a collision, and the
    item id is what identifies the row.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    return slug[:limit].rstrip("-")


def item_id_for(*, brief_id: str = "", event_id: str = "", title: str = "") -> str:
    """A deterministic id, so an interrupted backfill can simply be run again.

    Priority matters: a brief is the narrowest identity, then an event, then the title. Two
    different callers who know the same brief get the same id without coordinating.
    """
    seed = brief_id or event_id or title or "untitled"
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()
    return f"itm_{digest[:12]}"


def _word_count(body: str) -> int:
    return len((body or "").split())


def as_list(value: Any) -> list[Any]:
    """Coerce stored JSON (or a stray scalar) into a list, without ever losing content.

    A brief generated before the prompt contract settled can hold ``null``, a bare string, or
    a single object where a list was intended. Dropping those silently would delete caveats,
    so anything usable is wrapped rather than discarded.
    """
    if value is None:
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return [value] if value.strip() else []
        return parsed if isinstance(parsed, list) else [parsed]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


#: Internal name kept so older call sites and tests read the same function.
_as_list = as_list


class ContentStore:
    """Read/write access to ``content_items``, ``content_versions`` and ``content_states``.

    The connection is borrowed, never owned: the pipeline already opens one per command and
    passes it around, so this class must not commit or close behind its caller's back. Every
    mutating method commits, because the item row and its state-history row have to land
    together or not at all — a half-recorded move is worse than a refused one.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.conn = connection

    # -- reading ------------------------------------------------------------

    def get(self, item_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM content_items WHERE item_id = ?", (item_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def by_brief(self, brief_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM content_items WHERE brief_id = ?", (brief_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def by_event(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM content_items WHERE event_id = ?", (event_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def require(self, item_id: str) -> dict[str, Any]:
        item = self.get(item_id)
        if item is None:
            raise ContentError(f"no content item {item_id}")
        return item

    def versions(self, item_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM content_versions WHERE item_id = ? ORDER BY version",
            (item_id,),
        ).fetchall()
        return [_hydrate_version(row) for row in rows]

    def current_version(self, item_id: str) -> dict[str, Any] | None:
        """The version the item points at. Falls back to the highest stored version.

        The fallback exists because ``current_version`` is a plain integer column and a
        hand-edited row could point at something that was never written; reading the newest
        real version is more honest than returning nothing for content that plainly exists.
        """
        item = self.get(item_id)
        if item is None:
            return None
        pointer = int(item.get("current_version") or 0)
        if pointer > 0:
            row = self.conn.execute(
                "SELECT * FROM content_versions WHERE item_id = ? AND version = ?",
                (item_id, pointer),
            ).fetchone()
            if row is not None:
                return _hydrate_version(row)
        rows = self.versions(item_id)
        return rows[-1] if rows else None

    def history(self, item_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM content_states WHERE item_id = ? ORDER BY state_id",
            (item_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_items(
        self,
        *,
        state: str = "",
        domain: str = "",
        kind: str = "",
        include_archived: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Newest-touched first, which is what "what needs me now" means in practice."""
        clauses: list[str] = []
        params: list[Any] = []
        if state:
            if not lifecycle.is_state(state):
                raise ContentError(f"unknown state {state!r}")
            clauses.append("state = ?")
            params.append(state)
        if domain:
            clauses.append("domain = ?")
            params.append(domain)
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if not include_archived and not state:
            clauses.append("state <> ?")
            params.append(lifecycle.ARCHIVED)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        rows = self.conn.execute(
            f"SELECT * FROM content_items {where} ORDER BY updated_at DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        """Items per state. Every state appears, including the empty ones, so a panel
        cannot read "no row" as "no such stage"."""
        found = dict(
            self.conn.execute(
                "SELECT state, COUNT(*) FROM content_items GROUP BY state"
            ).fetchall()
        )
        return {state: int(found.get(state, 0)) for state in lifecycle.STATES}

    # -- writing ------------------------------------------------------------

    def create(
        self,
        *,
        kind: str = KIND_BRIEF,
        domain: str = "",
        title: str = "",
        event_id: str = "",
        brief_id: str = "",
        state: str = lifecycle.IDEA,
        item_id: str = "",
        created_at: str = "",
        reason: str = "",
        actor: str = "system",
    ) -> dict[str, Any]:
        """Register an item, or return the one that already stands for this brief/event.

        Idempotent by construction: the id is derived from ``brief_id``/``event_id``/title,
        and ``content_items.event_id`` carries a unique index, so an existing item is
        fetched rather than duplicated or updated. Creating an item never writes a version;
        content arrives through :meth:`add_version`.

        ``state`` here is the only way an item can begin anywhere but ``idea``. That is
        reserved for content that genuinely already exists — a brief written before this
        table did — and :mod:`lexbrief.content.backfill` is the only caller that uses it,
        with the reason recorded so the history says where the item came from.
        """
        if kind not in KINDS:
            raise ContentError(f"unknown content kind {kind!r}")
        if not lifecycle.is_state(state):
            raise ContentError(f"unknown state {state!r}")
        if event_id:
            existing = self.by_event(event_id)
            if existing is not None:
                return existing
        if brief_id:
            existing = self.by_brief(brief_id)
            if existing is not None:
                return existing
        now = created_at or utc_now()
        new_id = item_id or item_id_for(brief_id=brief_id, event_id=event_id, title=title)
        self.conn.execute(
            """
            INSERT INTO content_items (
                item_id, kind, domain, title, slug, state, event_id, brief_id,
                current_version, locked, created_at, updated_at, archived_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
            """,
            (
                new_id,
                kind,
                domain,
                title,
                slugify(title),
                state,
                event_id or None,
                brief_id or None,
                now,
                now,
                utc_now() if state == lifecycle.ARCHIVED else "",
            ),
        )
        if state != lifecycle.IDEA:
            self._record_state(
                new_id,
                from_state="",
                to_state=state,
                reason=reason or "created directly in this state",
                actor=actor,
            )
        self.conn.commit()
        item = self.require(new_id)
        return item

    def add_version(
        self,
        item_id: str,
        *,
        author: str = "agent",
        model: str = "",
        prompt_version: str = "",
        force: bool = False,
        reason: str = "",
        **fields: Any,
    ) -> int:
        """Append the next version and point the item at it. Returns the version number.

        Refuses unknown fields rather than ignoring them: a caller that meant to set
        ``headling`` should find out now, not in a month.

        The refusal that matters is the protected-state one. An item awaiting approval,
        scheduled, published or being analysed has left the private part of its life, so a
        new version needs ``force=True`` and a ``reason`` that will be stored next to the
        version and read back by whoever wonders what happened.
        """
        unknown = set(fields) - set(VERSION_FIELDS) - set(VERSION_LIST_FIELDS)
        if unknown:
            raise ContentError(f"not version fields: {', '.join(sorted(unknown))}")

        item = self.require(item_id)
        state = str(item.get("state") or lifecycle.IDEA)
        stored = int(
            self.conn.execute(
                "SELECT COUNT(*) FROM content_versions WHERE item_id = ?", (item_id,)
            ).fetchone()[0]
        )
        if force and not reason.strip():
            raise ContentError("force requires a reason so the overwrite is explainable")
        if not force:
            if int(item.get("locked") or 0):
                raise ContentError(
                    f"{item_id} is locked; pass force=True with a reason to add a version"
                )
            if stored and lifecycle.is_protected(state):
                raise ContentError(
                    f"{item_id} is {state}, which is committed content; a new version needs"
                    " force=True and a reason"
                )

        body = str(fields.get("body") or "")
        lists = {name: json.dumps(as_list(fields.get(name)), ensure_ascii=False) for name in VERSION_LIST_FIELDS}
        # Numbered from the highest version that exists, not from the row count: a hand-cleaned
        # table must not make the next insert collide with a version that is still stored.
        highest = int(
            self.conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM content_versions WHERE item_id = ?",
                (item_id,),
            ).fetchone()[0]
        )
        version = highest + 1
        self.conn.execute(
            """
            INSERT INTO content_versions (
                item_id, version, state, headline, lead, what_happened, body,
                why_it_matters, key_points_json, caveats_json,
                source_article_ids_json, word_count, author, model,
                prompt_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                version,
                state,
                str(fields.get("headline") or ""),
                str(fields.get("lead") or ""),
                str(fields.get("what_happened") or ""),
                body,
                str(fields.get("why_it_matters") or ""),
                lists["key_points_json"],
                lists["caveats_json"],
                lists["source_article_ids_json"],
                _word_count(body),
                author or "agent",
                model,
                prompt_version,
                utc_now(),
            ),
        )
        self.conn.execute(
            "UPDATE content_items SET current_version = ?, updated_at = ? WHERE item_id = ?",
            (version, utc_now(), item_id),
        )
        if reason.strip():
            self._record_state(
                item_id,
                from_state=state,
                to_state=state,
                reason=f"forced new version {version}: {reason.strip()}",
                actor=author or "agent",
            )
        self.conn.commit()
        return version

    def transition(
        self,
        item_id: str,
        to_state: str,
        *,
        reason: str = "",
        actor: str = "owner",
        force: bool = False,
    ) -> dict[str, Any]:
        """Move an item along the lifecycle and record that it happened.

        Same-state is a no-op that still returns the current facts, because the callers that
        get this wrong are retry loops, and a retry must not fabricate a second move.

        ``force`` bypasses the *lock* only. It never bypasses the lifecycle: there is no
        parameter on this earth that lets a draft jump to published, because the value of
        the machine is that it cannot be argued with.
        """
        item = self.require(item_id)
        current = str(item.get("state") or lifecycle.IDEA)
        if not lifecycle.is_state(to_state):
            raise ContentError(f"unknown state {to_state!r}")
        if current == to_state:
            return {"item_id": item_id, "state": to_state, "changed": False, "from": current}
        lifecycle.check(current, to_state, reason=reason)
        if int(item.get("locked") or 0) and not force:
            raise ContentError(
                f"{item_id} is locked; pass force=True with a reason to move it"
            )
        now = utc_now()
        self.conn.execute(
            "UPDATE content_items SET state = ?, updated_at = ?, archived_at = ?"
            " WHERE item_id = ?",
            (
                to_state,
                now,
                now if to_state == lifecycle.ARCHIVED else str(item.get("archived_at") or ""),
                item_id,
            ),
        )
        self._record_state(
            item_id, from_state=current, to_state=to_state, reason=reason, actor=actor
        )
        self.conn.commit()
        return {"item_id": item_id, "state": to_state, "changed": True, "from": current}

    def set_lock(
        self, item_id: str, locked: bool, *, actor: str = "owner", reason: str = ""
    ) -> dict[str, Any]:
        """Lock or unlock. Locking is always safe; unlocking needs a reason, because an
        unlocked published item is one keystroke away from being rewritten."""
        item = self.require(item_id)
        if not locked and not reason.strip():
            raise ContentError("unlocking requires a reason")
        self.conn.execute(
            "UPDATE content_items SET locked = ?, updated_at = ? WHERE item_id = ?",
            (1 if locked else 0, utc_now(), item_id),
        )
        self.conn.commit()
        return self.require(item_id)

    def set_title(self, item_id: str, title: str, *, actor: str = "owner") -> dict[str, Any]:
        """Retitle only. The slug follows; the body is a version's business, not this one's."""
        self.require(item_id)
        self.conn.execute(
            "UPDATE content_items SET title = ?, slug = ?, updated_at = ? WHERE item_id = ?",
            (title, slugify(title), utc_now(), item_id),
        )
        self.conn.commit()
        return self.require(item_id)

    def link_brief(self, item_id: str, brief_id: str) -> dict[str, Any]:
        """Attach the brief a hand-made item ended up writing, so export and review can find it."""
        self.require(item_id)
        self.conn.execute(
            "UPDATE content_items SET brief_id = ?, updated_at = ? WHERE item_id = ?",
            (brief_id, utc_now(), item_id),
        )
        self.conn.commit()
        return self.require(item_id)

    # -- internals ----------------------------------------------------------

    def _record_state(
        self,
        item_id: str,
        *,
        from_state: str,
        to_state: str,
        reason: str,
        actor: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO content_states (item_id, from_state, to_state, reason, actor, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item_id, from_state, to_state, reason.strip(), actor or "owner", utc_now()),
        )


def _hydrate_version(row: Any) -> dict[str, Any]:
    """Parse the JSON columns so callers never have to remember which ones are lists."""
    item = dict(row)
    for name in VERSION_LIST_FIELDS:
        item[name[: -len("_json")]] = as_list(item.get(name))
    return item


def summarise(store: ContentStore, item_id: str) -> dict[str, Any]:
    """What one item is, where it stands and how it got there — for panels and CLI output.

    Built only from stored rows. It never probes, never calls a model, and invents nothing
    when there is no content yet: an item with no versions says so.
    """
    item = store.require(item_id)
    version = store.current_version(item_id)
    state = str(item.get("state") or lifecycle.IDEA)
    return {
        "item_id": item_id,
        "kind": item.get("kind"),
        "domain": item.get("domain"),
        "title": item.get("title"),
        "slug": item.get("slug"),
        "state": state,
        "state_label": lifecycle.label(state),
        "state_meaning": lifecycle.meaning(state),
        "allowed_next": list(lifecycle.allowed_next(state)),
        "protected": lifecycle.is_protected(state),
        "terminal": lifecycle.is_terminal(state),
        "locked": bool(int(item.get("locked") or 0)),
        "event_id": item.get("event_id") or "",
        "brief_id": item.get("brief_id") or "",
        "current_version": int(item.get("current_version") or 0),
        "version_count": len(store.versions(item_id)),
        "has_content": version is not None,
        "headline": (version or {}).get("headline", ""),
        "word_count": (version or {}).get("word_count", 0),
        "author": (version or {}).get("author", ""),
        "model": (version or {}).get("model", ""),
        "prompt_version": (version or {}).get("prompt_version", ""),
        "steps_to_approval": lifecycle.distance_to_approval(state),
        "history": store.history(item_id),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
    }
