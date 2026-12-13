"""Editorial memory: what the owner said about a brief, and what they actually changed.

``editorial_feedback`` arrived with schema v5 with nothing in front of it — a table with no writer is
a room with no door. Two kinds of evidence about the house style already exist in this database and
neither one was readable as feedback:

* **Edits.** When the owner overwrites a brief, :meth:`~lexbrief.content.items.ContentStore.add_version`
  inserts a new ``content_versions`` row with ``author='owner'`` beside the agent's row. That is the
  most honest signal in the whole system — the owner did the work rather than describing it — but it
  lives as two blobs of text, so noticing "every lead he touches comes back four words shorter"
  meant reading briefs side by side by hand. :func:`measured_versions` turns those pairs into numbers.
* **Verdicts.** Approving and rejecting are already recorded in ``content_states`` with the reason the
  owner typed. :func:`capture` copies the *words* of a verdict into feedback so they can be read
  beside the edits, and nothing else: ``content_states`` stays the record of what happened to an item,
  which is why :func:`from_verdicts` carries the state id inside the feedback id.

A third kind, ``note``, is the only one a person writes directly: a sentence about the writing that
has no item to attach to yet. Because a note is the owner's words, :func:`record` refuses to let an
automation name sign one.

What this module deliberately does not do

* **It does not interpret.** :func:`names_fields` and :func:`direction` report which profile fields a
  sentence *mentions* and which way the owner wanted them to move, using the literal phrases listed in
  :data:`FIELD_PHRASES`, :data:`TRIM_WORDS` and :data:`EXPAND_WORDS`. They do not guess at tone, and
  they cannot produce a style change on their own — :mod:`lexbrief.analytics.learning` uses them to
  corroborate a measurement or to refuse a contradiction, never as the measurement.
* **It does not touch the content.** Every function here reads ``content_versions`` and writes
  ``editorial_feedback``. An owner's edit is never "learned from" by rewriting anything.
* **It does not cost anything.** No model call, no network. On an 8 GB machine the learning loop has to
  be runnable between briefs, so the reading side is plain SQL over rows that are already stored.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable, Iterable, Mapping, Sequence

from lexbrief.content import lifecycle, profiles
from lexbrief.processing.text import word_count
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import utc_now

#: The three kinds of memory this table holds. ``edit`` and ``verdict`` are derived from rows the
#: pipeline already writes; ``note`` is the only kind a person types, and it is the only kind whose
#: author has to be a human name.
KINDS: tuple[str, ...] = ("edit", "note", "verdict")

KIND_MEANINGS: dict[str, str] = {
    "edit": "the owner replaced an agent version with their own words, which is measured field by field",
    "note": "something the owner said about the writing, in their own words",
    "verdict": "the reason the owner gave when approving or rejecting an item",
}

#: ``applied`` means "this has been acted on". A capture pass never sets it — deciding that a piece of
#: feedback has been acted on belongs to whoever changes the profile, which is the owner.
APPLIED_VALUES: tuple[int, ...] = (0, 1)

# -- measurement -----------------------------------------------------------------------------
#
# These are the counters the profile's fields are read with, so a number here and the same number in
# ``lexbrief.evaluation`` have to mean the same thing. ``tests/test_content_feedback.py`` pins that
# agreement against the evaluator's own sentence counter, because a measurement nobody checks against
# the score it is supposed to explain is a coincidence waiting to drift.

_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n+")
_JSON_LIST_FIELDS = {
    "key_points": "key_points_json",
    "caveats": "caveats_json",
}


def _text(value: object) -> str:
    return str(value or "")


def _count_words(value: object) -> int:
    return word_count(_text(value))


def _count_sentences(value: object) -> int:
    text = _text(value).strip()
    if not text:
        return 0
    return max(1, len(_SENTENCE_END.findall(text)))


def _count_paragraphs(value: object) -> int:
    text = _text(value).strip()
    if not text:
        return 0
    return len([part for part in _PARAGRAPH_BREAK.split(text) if part.strip()])


def _count_list(row: Mapping[str, Any], column: str) -> int:
    raw = row.get(column)
    if isinstance(raw, (list, tuple)):
        return len([item for item in raw if str(item or "").strip()])
    try:
        data = json.loads(str(raw or "[]"))
    except json.JSONDecodeError:
        return 0
    if not isinstance(data, list):
        return 0
    return len([item for item in data if str(item or "").strip()])


def _what_happened(row: Mapping[str, Any]) -> str:
    """The middle section, derived from ``body`` when the version did not store it separately.

    This is the same fallback :func:`lexbrief.evaluation.brief_from_row` uses, and it has to be: a
    version written before ``what_happened`` was its own column would otherwise measure as zero words
    here while the evaluator scores it at two hundred, and the two numbers are supposed to describe the
    same paragraph.
    """
    stored = _text(row.get("what_happened")).strip()
    if stored:
        return stored
    rest = _text(row.get("body")).strip()
    lead = _text(row.get("lead"))
    why = _text(row.get("why_it_matters"))
    if lead and rest.startswith(lead):
        rest = rest[len(lead) :].strip()
    if why and rest.endswith(why):
        rest = rest[: -len(why)].rstrip()
    return rest


def _body_words(row: Mapping[str, Any]) -> int:
    """Lead + what_happened + why_it_matters, which is what the prompt's body budget means.

    The stored ``word_count`` column counts the ``body`` column instead, and those two drift apart the
    moment an owner rewrites the lead without retyping the body. The profile field is a promise about
    the three parts, so it is measured as the three parts — with the column kept as a fallback for a
    version that stores only a body.
    """
    total = (
        _count_words(row.get("lead"))
        + _count_words(_what_happened(row))
        + _count_words(row.get("why_it_matters"))
    )
    return total or int(row.get("word_count") or 0) or _count_words(row.get("body"))


#: profile field -> how a stored version is measured for it. Keys are exactly
#: :data:`lexbrief.content.profiles.FIELDS`, which :func:`check_measures` asserts, so a field added to
#: the profile without a counter is caught by a test rather than by a missing column at 6 a.m.
MEASURES: dict[str, Callable[[Mapping[str, Any]], int]] = {
    "headline_words": lambda row: _count_words(row.get("headline")),
    "lead_words": lambda row: _count_words(row.get("lead")),
    "lead_sentences": lambda row: _count_sentences(row.get("lead")),
    "body_words": _body_words,
    "what_happened_words": lambda row: _count_words(_what_happened(row)),
    "what_happened_paragraphs": lambda row: _count_paragraphs(_what_happened(row)),
    "why_it_matters_words": lambda row: _count_words(row.get("why_it_matters")),
    "key_points": lambda row: _count_list(row, "key_points_json"),
    "caveats": lambda row: _count_list(row, "caveats_json"),
}

#: What the owner's words have to say before a sentence counts as pointing at a field. Literal,
#: case-folded substrings only — a list a person can read and argue with, rather than an embedding.
FIELD_PHRASES: dict[str, tuple[str, ...]] = {
    "headline_words": ("headline", "title", "headling"),
    "lead_words": ("lead", "first sentence", "opening", "standfirst", "intro"),
    "lead_sentences": ("one sentence", "two sentences", "single sentence", "run-on"),
    "body_words": ("too long", "too short", "wordy", "length", "shorter", "longer", "brief is"),
    "what_happened_words": ("what happened", "middle section", "body paragraphs"),
    "what_happened_paragraphs": ("paragraph", "paragraphs", "wall of text"),
    "why_it_matters_words": ("why it matters", "so what", "significance", "consequence"),
    "key_points": ("key point", "key points", "takeaway", "bullet"),
    "caveats": ("caveat", "caveats", "hedg", "unverified", "uncertain"),
}

#: Words that mean "make this smaller". Deliberately short: the owner's own phrasing gets recorded
#: verbatim in the proposal's evidence, so an unreadable phrase simply fails to match.
TRIM_WORDS: tuple[str, ...] = (
    "too long",
    "too many",
    "too wordy",
    "trim",
    "cut",
    "shorter",
    "tighten",
    "fewer",
    "reduce",
    "condense",
)

#: Words that mean "make this bigger".
EXPAND_WORDS: tuple[str, ...] = (
    "too short",
    "too few",
    "more",
    "longer",
    "add",
    "expand",
    "deeper",
    "extra",
)


class FeedbackError(RuntimeError):
    """A memory action this build refuses.

    ``kind`` separates a bad word from a permission, so the CLI can exit 2 on the first and 1 on the
    second, the same way :class:`lexbrief.content.profiles.ProfileError` does.
    """

    kind = "feedback_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


def require_kind(kind: object) -> str:
    value = _text(kind).strip().casefold()
    if value not in KINDS:
        raise FeedbackError(
            f"feedback is {' or '.join(KINDS)}, not {kind!r}", kind="bad_kind"
        )
    return value


def require_speaker(kind: str, actor: object, *, action: str) -> str:
    """Whoever signed a *note* has to be a person.

    ``edit`` and ``verdict`` rows describe things the database already knows, so a scheduled capture
    may write them under its own automation name. A note is somebody's opinion about the writing, and
    an agent that could sign one could also supply the evidence its own proposals rest on.
    """
    who = _text(actor).strip()
    if not who:
        raise FeedbackError(f"{action} needs an actor name so the memory is attributable", kind="no_actor")
    if kind == "note" and who.casefold() in profiles.AUTOMATION_ACTORS:
        raise FeedbackError(
            f"{action} a note as {who!r} is refused: {who} is an automation name, and an agent may"
            " record what the owner changed but not what the owner thinks",
            kind="not_the_owner",
        )
    return who


# -- reading stored content --------------------------------------------------------------------


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1", (name,)
        ).fetchone()
    )


def measure(row: Mapping[str, Any]) -> dict[str, int]:
    """Every profile number a stored version can be measured for."""
    return {field: int(counter(row) or 0) for field, counter in MEASURES.items()}


def versions(
    conn: sqlite3.Connection,
    *,
    since: str = "",
    until: str = "",
    item_id: str = "",
    author: str = "",
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Stored versions with their measurements, oldest first.

    Reads the columns as they are; nothing here decides whether a version is *good*, and nothing here
    knows which version an item currently points at — :func:`measured_versions` handles the pairing.
    """
    if not _table(conn, "content_versions"):
        return []
    sql = "SELECT * FROM content_versions WHERE 1 = 1"
    args: list[Any] = []
    if item_id:
        sql += " AND item_id = ?"
        args.append(item_id)
    if author:
        sql += " AND author = ?"
        args.append(author)
    if since:
        sql += " AND date(created_at) >= date(?)"
        args.append(since)
    if until:
        sql += " AND date(created_at) <= date(?)"
        args.append(until)
    sql += " ORDER BY created_at, item_id, version"
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    out: list[dict[str, Any]] = []
    for found in conn.execute(sql, args).fetchall():
        row = dict(found)
        row["measured"] = measure(row)
        out.append(row)
    return out


def measured_versions(
    conn: sqlite3.Connection,
    *,
    since: str = "",
    until: str = "",
    limit: int = 0,
) -> dict[str, Any]:
    """Every owner rewrite of an agent version, as numbers on both sides.

    For each item, the highest agent version below each owner version is the thing that was edited,
    which is what "the owner changed the lead" actually means in a table that keeps every version. A
    version with no author recorded (``'agent'`` is the column default, so a row written before
    ``author`` meant anything reads as agent's) is treated as the agent's side of a pair rather than
    the owner's, and an owner version with nothing under it is counted in ``unpaired`` instead of
    being invented.

    ``deltas`` is owner minus agent, so a negative headline delta is a trim.
    """
    rows = versions(conn, since=since, until=until, limit=0)
    by_item: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_item.setdefault(str(row.get("item_id") or ""), []).append(row)

    pairs: list[dict[str, Any]] = []
    unpaired: list[dict[str, Any]] = []
    owner_versions = 0
    for item_id, group in sorted(by_item.items()):
        group.sort(key=lambda row: int(row.get("version") or 0))
        for index, row in enumerate(group):
            if _text(row.get("author")).strip().casefold() != "owner":
                continue
            owner_versions += 1
            here = int(row.get("version") or 0)
            earlier = [
                prior
                for prior in group[:index]
                if int(prior.get("version") or 0) < here
            ]
            if not earlier:
                unpaired.append(
                    {
                        "item_id": item_id,
                        "version": int(row.get("version") or 0),
                        "reason": "no earlier version of this item to compare it against",
                    }
                )
                continue
            base = earlier[-1]
            agent_measured = base.get("measured") or {}
            owner_measured = row.get("measured") or {}
            pairs.append(
                {
                    "item_id": item_id,
                    "from_version": int(base.get("version") or 0),
                    "to_version": int(row.get("version") or 0),
                    "created_at": _text(row.get("created_at")),
                    "from_author": _text(base.get("author") or "agent"),
                    "agent": dict(agent_measured),
                    "owner": dict(owner_measured),
                    "deltas": {
                        field: int(owner_measured.get(field) or 0)
                        - int(agent_measured.get(field) or 0)
                        for field in MEASURES
                    },
                }
            )
    if limit:
        pairs = pairs[: max(1, int(limit))]
    return {
        "pairs": pairs,
        "unpaired": unpaired,
        "owner_versions": owner_versions,
        "versions_read": len(rows),
        "items_read": len(by_item),
        "fields": list(MEASURES),
    }


def edit_summary(pair: Mapping[str, Any]) -> str:
    """One line describing what an owner's rewrite did to the measured fields.

    Only fields that actually moved appear, because a capture that writes "lead 48 → 48 words" five
    hundred times makes the memory unreadable and teaches the learner nothing.
    """
    labels = {field: profiles.FIELDS[field]["label"] for field in MEASURES}
    moved: list[str] = []
    for field in MEASURES:
        agent = int((pair.get("agent") or {}).get(field) or 0)
        owner = int((pair.get("owner") or {}).get(field) or 0)
        if agent == owner:
            continue
        moved.append(f"{labels[field]} {agent} to {owner}")
    if not moved:
        return "rewritten with no change to any measured length"
    return "owner edit: " + ", ".join(moved)


# -- the memory table --------------------------------------------------------------------------


def record(
    conn: sqlite3.Connection,
    *,
    item_id: str = "",
    kind: str = "note",
    text: str,
    actor: str = "",
    version: int = 0,
    feedback_id: str = "",
    applied: bool = False,
    created_at: str = "",
) -> dict[str, Any]:
    """Store one piece of editorial memory. Returns the row, with ``created`` saying whether it is new.

    The id is derived from the contents unless a caller passes one, so a capture pass that runs twice
    cannot double up, and a note typed twice by hand genuinely *is* the same note twice.

    ``created_at`` is the moment the *editorial act* happened, not the moment this row was written. A
    hand-typed note leaves it empty and gets now, which is when it happened. A captured rewrite or
    verdict passes the version's or the transition's own timestamp, because that is the date a window is
    asked about: a capture run in March must not make a November edit look like November's work was
    never done.
    """
    key = require_kind(kind)
    body = " ".join(_text(text).split())
    if not body:
        raise FeedbackError(
            f"a {key} has to say something; empty feedback is stored nowhere", kind="empty_text"
        )
    who = require_speaker(key, actor or "owner", action="record")
    if not _table(conn, "editorial_feedback"):
        raise FeedbackError("this database has no editorial_feedback table", kind="missing_table")
    if item_id and not conn.execute(
        "SELECT 1 FROM content_items WHERE item_id = ? LIMIT 1", (item_id,)
    ).fetchone():
        raise FeedbackError(f"no content item {item_id}", kind="unknown_item")

    ident = feedback_id or deterministic_id("fdb", key, item_id, body, who)
    moment = _text(created_at) or utc_now()
    existing = conn.execute(
        "SELECT feedback_id FROM editorial_feedback WHERE feedback_id = ?", (ident,)
    ).fetchone()
    if existing:
        return {
            "feedback_id": ident,
            "created": False,
            "kind": key,
            "item_id": item_id,
            "text": body,
            "actor": who,
            "created_at": moment,
            "reason": "this exact piece of feedback is already stored",
        }
    conn.execute(
        "INSERT INTO editorial_feedback (feedback_id, item_id, version, kind, text, actor, applied,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ident,
            item_id or None,
            int(version or 0),
            key,
            body[:2000],
            who,
            1 if applied else 0,
            moment,
        ),
    )
    conn.commit()
    return {
        "feedback_id": ident,
        "created": True,
        "kind": key,
        "item_id": item_id,
        "version": int(version or 0),
        "text": body[:2000],
        "actor": who,
        "applied": 1 if applied else 0,
        "created_at": moment,
    }


def from_versions(
    conn: sqlite3.Connection,
    *,
    actor: str = "learning-agent",
    since: str = "",
    until: str = "",
    apply: bool = False,
) -> dict[str, Any]:
    """Turn stored owner rewrites into ``edit`` rows — the "capture from your edits" half.

    Idempotent by construction: the id is derived from the item and version pair, so a second pass
    reports the row as already present instead of writing it again. With ``apply=False`` the function
    reads and reports only, which is what the CLI's read verbs use.
    """
    data = measured_versions(conn, since=since, until=until)
    out: list[dict[str, Any]] = []
    for pair in data["pairs"]:
        body = edit_summary(pair)
        entry = {
            "feedback_id": deterministic_id(
                "fdb", "edit", pair["item_id"], pair["to_version"]
            ),
            "item_id": pair["item_id"],
            "kind": "edit",
            "text": body,
            "version": pair["to_version"],
            # The rewrite is the owner's work whether or not the capture pass ran at 3am, and
            # ``measured_versions`` only pairs versions authored by 'owner' in the first place.
            "actor": "owner",
            "measured": {
                "from_version": pair["from_version"],
                "agent": pair["agent"],
                "owner": pair["owner"],
                "deltas": pair["deltas"],
                "at": str(pair.get("created_at") or ""),
                "captured_by": _text(actor) or "owner",
            },
        }
        out.append(entry)
    written = 0
    if apply:
        for entry in out:
            result = record(
                conn,
                item_id=entry["item_id"],
                kind="edit",
                text=entry["text"],
                actor=entry["actor"],
                version=entry["version"],
                feedback_id=entry["feedback_id"],
                created_at=entry["measured"]["at"],
            )
            written += 1 if result["created"] else 0
    return {
        "apply": bool(apply),
        "pairs": len(out),
        "owner_versions": data["owner_versions"],
        "unpaired": len(data["unpaired"]),
        "would_record": out if not apply else [],
        "recorded": written,
        "already_stored": len(out) - written if apply else 0,
    }


#: The states that record a judgement about the writing. ``approval``, ``rejected``,
#: ``correction_required`` and ``cancelled`` are the owner deciding something about a piece;
#: ``scheduled`` and ``published`` are the same judgement further down the line, and copying them too
#: would double every approval. ``failed`` is a model or feed error, not an opinion, and ``drafting``
#: rows in this database were written by the Phase 2 backfill — capturing either would teach the
#: learner to treat a plumbing event as editorial feedback.
VERDICT_STATES: frozenset[str] = frozenset(
    {
        lifecycle.APPROVAL,
        lifecycle.CANCELLED,
        lifecycle.CORRECTION_REQUIRED,
        lifecycle.REJECTED,
    }
)

#: One kind for all four states, because the state name is inside the text and the learner reads the
#: words, not a code.
VERDICT_KIND = "verdict"


def from_verdicts(
    conn: sqlite3.Connection,
    *,
    actor: str = "learning-agent",
    since: str = "",
    until: str = "",
    apply: bool = False,
) -> dict[str, Any]:
    """Copy the *reasons* behind real verdicts into memory, keeping the state row as the record.

    Only transitions that carry a reason are captured: an approval with no comment has already been
    written down as an approval, and duplicating it adds noise to the table the learner reads. The
    feedback id embeds the ``state_id``, so re-running this cannot produce a second copy of the same
    verdict and the row can always be traced back to the transition it came from.

    The row is credited to whoever typed the reason, not to the pass that copied it. ``actor`` is the
    fallback for a state written without one, and the distinction matters downstream: a rejection
    reason is the only place the owner explains themselves in words, and the learner needs to know
    whether the sentence came from a person or from a pipeline that is describing its own error.
    """
    if not _table(conn, "content_states"):
        return {"apply": bool(apply), "verdicts": 0, "recorded": 0, "would_record": []}
    sql = (
        "SELECT state_id, item_id, to_state, reason, actor, created_at FROM content_states"
        " WHERE reason IS NOT NULL AND trim(reason) <> ''"
    )
    args: list[Any] = []
    if since:
        sql += " AND date(created_at) >= date(?)"
        args.append(since)
    if until:
        sql += " AND date(created_at) <= date(?)"
        args.append(until)
    sql += " ORDER BY state_id"
    out: list[dict[str, Any]] = []
    for found in conn.execute(sql, args).fetchall():
        state = dict(found)
        to_state = _text(state.get("to_state")).strip().casefold()
        if to_state not in VERDICT_STATES:
            continue
        body = f"{to_state}: {' '.join(_text(state.get('reason')).split())}"
        speaker = _text(state.get("actor")) or _text(actor) or "owner"
        out.append(
            {
                "feedback_id": deterministic_id("fdb", "state", state["state_id"]),
                "item_id": _text(state.get("item_id")),
                "kind": VERDICT_KIND,
                "text": body,
                "version": 0,
                "actor": speaker,
                "measured": {
                    "state_id": state["state_id"],
                    "to_state": to_state,
                    "recorded_by": speaker,
                    "captured_by": _text(actor) or "owner",
                    "at": _text(state.get("created_at")),
                },
            }
        )
    written = 0
    if apply:
        for entry in out:
            result = record(
                conn,
                item_id=entry["item_id"],
                kind=VERDICT_KIND,
                text=entry["text"],
                actor=entry["actor"],
                feedback_id=entry["feedback_id"],
                created_at=entry["measured"]["at"],
            )
            written += 1 if result["created"] else 0
    return {
        "apply": bool(apply),
        "verdicts": len(out),
        "would_record": out if not apply else [],
        "recorded": written,
        "already_stored": len(out) - written if apply else 0,
    }


def capture(
    conn: sqlite3.Connection,
    *,
    actor: str = "learning-agent",
    since: str = "",
    until: str = "",
    apply: bool = False,
) -> dict[str, Any]:
    """Read every stored signal and report what memory is missing; write it only when told to.

    This is the step that makes the owner's past work legible without them doing anything, and it is
    safe to run on a schedule because both halves key their rows off ids the pipeline already minted.
    """
    edits = from_versions(conn, actor=actor, since=since, until=until, apply=apply)
    verdicts = from_verdicts(conn, actor=actor, since=since, until=until, apply=apply)
    return {
        "apply": bool(apply),
        "edits": edits,
        "verdicts": verdicts,
        "recorded": edits["recorded"] + verdicts["recorded"],
        "pending": (edits["pairs"] if not apply else 0) + (verdicts["verdicts"] if not apply else 0),
        "window": {"since": since or "", "until": until or ""},
        "generated_at": utc_now(),
    }


def get(conn: sqlite3.Connection, feedback_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM editorial_feedback WHERE feedback_id = ?", (feedback_id,)
    ).fetchone() if _table(conn, "editorial_feedback") else None
    if not row:
        raise FeedbackError(f"no feedback {feedback_id}", kind="unknown_id")
    return dict(row)


def list_rows(
    conn: sqlite3.Connection,
    *,
    item_id: str = "",
    kind: str = "",
    applied: int | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Stored memory, newest first, with the item it belongs to when it has one."""
    if not _table(conn, "editorial_feedback"):
        return []
    sql = "SELECT * FROM editorial_feedback WHERE 1 = 1"
    args: list[Any] = []
    if item_id:
        sql += " AND item_id = ?"
        args.append(item_id)
    if kind:
        sql += " AND kind = ?"
        args.append(require_kind(kind))
    if applied is not None:
        sql += " AND applied = ?"
        args.append(int(applied))
    sql += " ORDER BY created_at DESC, feedback_id"
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    rows = [dict(found) for found in conn.execute(sql, args).fetchall()]
    for row in rows:
        row["fields"] = names_fields(row.get("text"))
        row["direction"] = direction(row.get("text"))["value"]
    return rows


def counts(conn: sqlite3.Connection) -> dict[str, Any]:
    """How much memory exists, by kind, and how much of it nobody has acted on yet."""
    if not _table(conn, "editorial_feedback"):
        return {"total": 0, "by_kind": {}, "items": 0, "unapplied": 0, "by_actor": {}}
    total = int(
        conn.execute("SELECT COUNT(*) FROM editorial_feedback").fetchone()[0] or 0
    )
    by_kind = {
        str(row["kind"]): int(row["n"] or 0)
        for row in conn.execute(
            "SELECT kind, COUNT(*) AS n FROM editorial_feedback GROUP BY kind ORDER BY n DESC, kind"
        ).fetchall()
    }
    by_actor = {
        str(row["actor"] or ""): int(row["n"] or 0)
        for row in conn.execute(
            "SELECT actor, COUNT(*) AS n FROM editorial_feedback GROUP BY actor ORDER BY n DESC, actor"
        ).fetchall()
    }
    items = int(
        conn.execute(
            "SELECT COUNT(DISTINCT item_id) FROM editorial_feedback WHERE item_id IS NOT NULL"
        ).fetchone()[0]
        or 0
    )
    unapplied = int(
        conn.execute(
            "SELECT COUNT(*) FROM editorial_feedback WHERE applied = 0"
        ).fetchone()[0]
        or 0
    )
    return {"total": total, "by_kind": by_kind, "items": items, "unapplied": unapplied, "by_actor": by_actor}


def mark_applied(
    conn: sqlite3.Connection, feedback_id: str, *, actor: str = "", applied: bool = True
) -> dict[str, Any]:
    """Say whether a piece of memory has been acted on. The only other write this module makes."""
    row = get(conn, feedback_id)
    who = _text(actor).strip() or "owner"
    conn.execute(
        "UPDATE editorial_feedback SET applied = ? WHERE feedback_id = ?",
        (1 if applied else 0, feedback_id),
    )
    conn.commit()
    return {"feedback_id": feedback_id, "applied": 1 if applied else 0, "actor": who, "row": row}


# -- reading the owner's words -------------------------------------------------------------------


def _fold(value: object) -> str:
    return " ".join(_text(value).casefold().split())


def names_fields(text: object) -> dict[str, list[str]]:
    """Which profile fields a sentence names, and the exact phrase that named each one.

    Substring matching against :data:`FIELD_PHRASES` and nothing else. A sentence that could be about
    the lead but does not say so names nothing — an unprovable inference is worse than a missed one,
    because the missed one shows up again tomorrow.
    """
    hay = _fold(text)
    if not hay:
        return {}
    out: dict[str, list[str]] = {}
    for field, phrases in FIELD_PHRASES.items():
        hits = [phrase for phrase in phrases if phrase in hay]
        if hits:
            out[field] = hits
    return out


def direction(text: object) -> dict[str, Any]:
    """Whether the owner wanted less or more, from the literal words they used.

    ``value`` is -1, 0 or +1; ``conflict`` flags a sentence that asks for both, which the learner treats
    as no signal at all rather than as a tie-break.
    """
    hay = _fold(text)
    trims = [phrase for phrase in TRIM_WORDS if phrase in hay]
    expands = [phrase for phrase in EXPAND_WORDS if phrase in hay]
    if trims and expands:
        return {"value": 0, "trim": trims, "expand": expands, "conflict": True}
    if trims:
        return {"value": -1, "trim": trims, "expand": [], "conflict": False}
    if expands:
        return {"value": 1, "trim": [], "expand": expands, "conflict": False}
    return {"value": 0, "trim": [], "expand": [], "conflict": False}


def evidence_text(rows: Iterable[Mapping[str, Any]], *, limit: int = 4) -> list[str]:
    """The owner's own sentences, quoted, capped, so a proposal's evidence is checkable by reading it."""
    out: list[str] = []
    for row in rows:
        body = " ".join(_text(row.get("text")).split())
        if not body:
            continue
        who = _text(row.get("actor") or "owner")
        out.append(f'{who}: "{body}"')
        if len(out) >= max(1, int(limit)):
            break
    return out


def render(rows: Sequence[Mapping[str, Any]], *, limit_width: int = 46) -> list[str]:
    """Memory as a person reads it: when, about what, and what was said."""
    if not rows:
        return ["no editorial feedback stored yet"]
    out = [
        f"{'kind':<8}  {'item':<14}  {'applied':<7}  note",
        f"{'-' * 8}  {'-' * 14}  {'-' * 7}  {'-' * limit_width}",
    ]
    for row in rows:
        note = " ".join(_text(row.get("text")).split())
        if len(note) > limit_width:
            note = note[: max(1, limit_width - 1)] + "…"
        out.append(
            f"{_text(row.get('kind') or 'note'):<8}  "
            f"{(_text(row.get('item_id')) or '-')[:14]:<14}  "
            f"{'yes' if int(row.get('applied') or 0) else 'no':<7}  {note}"
        )
    return out


def explain(
    conn: sqlite3.Connection, *, item_id: str = "", limit: int = 12
) -> list[str]:
    """A short read-out of what the memory holds and what it does not."""
    data = counts(conn)
    lines = [
        f"{data['total']} feedback row(s) across {data['items']} item(s); "
        f"{data['unapplied']} not yet marked applied",
    ]
    if data["by_kind"]:
        lines.append(
            "  by kind: " + ", ".join(f"{name} {n}" for name, n in data["by_kind"].items())
        )
    else:
        lines.append(
            "  nothing captured yet: owner edits are measured from content_versions rows authored by"
            " 'owner', and verdicts from content_states rows that carry a reason"
        )
    rows = list_rows(conn, item_id=item_id, limit=limit)
    for row in rows:
        named = ", ".join(sorted(row.get("fields") or {}))
        arrow = {-1: "wants less", 1: "wants more"}.get(int(row.get("direction") or 0), "no direction word")
        lines.append(
            f"  {row['kind']:<8} {(_text(row.get('item_id')) or '-')[:14]:<14} "
            f"{'names ' + named if named else 'names no field':<26} {arrow}"
        )
    return lines


def check_measures() -> list[str]:
    """Every owned field is measurable and every phrase key is a real field. Returns the problems."""
    problems: list[str] = []
    missing = [field for field in profiles.FIELDS if field not in MEASURES]
    extra = [field for field in MEASURES if field not in profiles.FIELDS]
    if missing:
        problems.append("no counter for " + ", ".join(missing))
    if extra:
        problems.append("counter for a field the profile does not own: " + ", ".join(extra))
    unknown = [field for field in FIELD_PHRASES if field not in profiles.FIELDS]
    if unknown:
        problems.append("phrase table names a field the profile does not own: " + ", ".join(unknown))
    unphrased = [field for field in profiles.FIELDS if field not in FIELD_PHRASES]
    if unphrased:
        problems.append("no phrases map to " + ", ".join(unphrased))
    return problems
