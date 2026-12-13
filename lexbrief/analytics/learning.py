"""The Editorial Learning Agent: what the owner's rewrites say about the house style, as diffs.

This module reads. It measures the gap between what the model wrote and what the owner left the piece
at, turns that gap into a proposed change to one profile field at a time, writes the proposal into
``profile_proposals`` with the numbers that produced it, and stops. Making the change *live* is a
separate call with the owner's own name on it, in :func:`decide`. Nothing in this file rewrites a
brief, moves an item's state, calls a model, or touches the network.

Why a proposal and not a write

    :mod:`lexbrief.content.profiles` already refuses to let an automation name approve a profile, and
    this module keeps to the same line for a second reason: a style learned from four edits is a
    reasonable guess, and a guess that silently changes what the next hundred briefs look like is the
    kind of failure nobody sees until the paper starts sounding wrong. So :func:`propose` may only
    write ``status='proposed'``, and :func:`decide` — which requires a human name — is what moves it.

What counts as evidence

    **Owner rewrites**, measured field by field by
    :func:`lexbrief.content.feedback.measured_versions`. An owner who shortens a lead from 62 words to
    51 has stated a preference with their hands, and that is worth more than any sentence they could
    type. Nothing else is a measurement: the model's own output cannot be evidence about the model's
    output, and the analytics numbers describe readers rather than the editor's taste.

    **The owner's words** (``editorial_feedback``) play two smaller, honest roles. They name the field
    an edit moved, and they can *veto* a proposal their sentence contradicts — if the numbers say the
    lead should stretch and a note says the lead is too long, the field is reported as conflicting
    rather than resolved by picking a side. A sentence can never produce a diff on its own.
    :func:`lexbrief.content.feedback.names_fields` is a literal phrase list, and the phrases that
    matched are printed in the evidence, so an owner can check the reading rather than trust it.

Three refusals before a number becomes a recommendation

    The same shape :mod:`lexbrief.analytics.reports` uses, for the same reason (§19: a single post
    proves nothing): a sample too small to argue from, a measurement of one piece rather than a
    comparison across pieces, and a change the owner has already decided. Each refusal is *reported* in
    the batch's ``held`` list with its number in the sentence, never dropped, because "the agent
    noticed three fields and said nothing about them" is indistinguishable from a bug.

On a machine with no owner edits this module proposes nothing and says so, which is the correct answer
rather than an empty one. That is the present state of this installation: every stored version has
``author='agent'``, so there is nothing measured to learn from yet. See :func:`sample` and
:func:`explain`.
"""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any, Iterable, Mapping, Sequence

from lexbrief.analytics import reports, store
from lexbrief.content import feedback, profiles
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import utc_now

#: §19 again, as the same number the reports use. One constant for both, so a report and a proposal
#: batch cannot disagree about what "enough" means on the machine that produced them.
DEFAULT_MINIMUM_N = reports.DEFAULT_MINIMUM_N

#: A comparison needs two terms, and here the terms are pieces. One item edited five times is one
#: piece of evidence about one article, not a house style.
MINIMUM_PIECES = reports.MINIMUM_UNITS

#: ``profile_proposals.status``, matching the schema CHECK. ``proposed`` is the only value this
#: module's own writes may produce.
STATUSES: tuple[str, ...] = ("proposed", "approved", "rejected", "reversed")

PROPOSED_STATUS = "proposed"

#: What the owner can say about a diff, and the state each word leaves it in.
VERDICTS: dict[str, str] = {"approve": "approved", "reject": "rejected", "reverse": "reversed"}

#: Words a caller may use for the same decision, so the CLI does not need its own synonym table.
VERDICT_ALIASES: dict[str, str] = {
    "accept": "approve",
    "accepted": "approve",
    "apply": "approve",
    "refuse": "reject",
    "decline": "reject",
    "undo": "reverse",
    "revert": "reverse",
    "roll-back": "reverse",
}

#: How wide a band a proposal may leave a field at, as a fraction of that field's hard span. The
#: owner's middle 60% of five or six edits is a narrow strip, and turning "headline length" into a
#: two-word window would make every future brief wrong in a way nobody asked for.
MIN_SPAN_RATIO = 0.1

#: Counted fields get a floor of 1 rather than 2, because a span of 2 (say 3-5 paragraphs) is already
#: tight and forcing it wider would undo the point of learning it.
COUNTED_FIELDS: frozenset[str] = frozenset(
    {"lead_sentences", "what_happened_paragraphs", "key_points", "caveats"}
)

#: Printed after each range, because "6-12" needs a noun.
UNITS: dict[str, str] = {
    "headline_words": "words",
    "lead_words": "words",
    "lead_sentences": "sentences",
    "body_words": "words",
    "what_happened_words": "words",
    "what_happened_paragraphs": "paragraphs",
    "why_it_matters_words": "words",
    "key_points": "key points",
    "caveats": "caveats",
}

#: Which two values of the owner's own numbers become the proposed band, and how they are described in
#: prose. "p20 6, p80 12" is a statistic; "the middle four fifths of your rewrites landed between 6
#: and 12 words" is the same fact in language, and the reason text uses the second form with the
#: numbers beside it.
LOWER_QUANTILE = 0.2
UPPER_QUANTILE = 0.8
QUANTILE_WORD = "the middle four fifths of them"

#: How many evidence entries a rendered diff lists before switching to a bare count.
LIST_EXAMPLES = 3

#: The actor a scheduled run proposes under. Deliberately a member of
#: :data:`lexbrief.content.profiles.AUTOMATION_ACTORS`: the name records that a program wrote the row,
#: and is exactly why that same name cannot approve it.
DEFAULT_ACTOR = "learning-agent"

#: ``limit=0`` for ``feedback.list_rows`` means "every row", which is what the evidence pass needs: a
#: note from three weeks ago is still the owner's opinion about the same field.
ALL_ROWS = 0


class LearningError(store.AnalyticsError):
    """A learning action this build refuses.

    Subclasses the analytics error so the CLI's existing ``kind`` handling — exit 2 for a bad word, 1
    for a permission or a missing table — covers it without new branches.
    """


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _loads(raw: object, fallback: Any) -> Any:
    try:
        return json.loads(str(raw)) if raw not in (None, "") else fallback
    except json.JSONDecodeError:
        return fallback


def _pair(raw: object) -> list[int]:
    data = _loads(raw, []) if not isinstance(raw, (list, tuple)) else list(raw)
    return [int(item) for item in data] if isinstance(data, (list, tuple)) else []


# -------------------------------------------------------------------------------------- measuring


def percentile(values: Sequence[int], quantile: float) -> int:
    """Nearest-rank percentile: the smallest stored value at least ``quantile`` of the way up.

    Nearest-rank rather than interpolated, because interpolation invents numbers. With five owner edits
    at 6, 8, 9, 11 and 14 words the middle of the data is a subset of those values, not a 9.4 that
    nobody wrote.
    """
    ordered = sorted(int(value) for value in values)
    if not ordered:
        return 0
    rank = max(1, math.ceil(float(quantile) * len(ordered)))
    return ordered[min(len(ordered) - 1, rank - 1)]


def _mean(values: Sequence[int]) -> float:
    if not values:
        return 0.0
    return round(sum(values) / len(values), 1)


def _day(value: object) -> str:
    text = _text(value)
    return text[:10] if text else ""


def in_window(created_at: object, since: str, until: str) -> bool:
    """Whether a stored timestamp falls in ``[since, until]`` by date, with empty ends open.

    Compared on the first ten characters, which is the ``YYYY-MM-DD`` every writer in this project
    produces, so a window is a date question rather than a timezone one.
    """
    day = _day(created_at)
    if not day:
        return not since and not until
    if since and day < _day(since):
        return False
    if until and day > _day(until):
        return False
    return True


def current_bands(conn: sqlite3.Connection, *, name: str = profiles.DEFAULT_PROFILE) -> dict[str, list[int]]:
    """The numbers a brief would be written to right now — approved profile where there is one.

    :func:`lexbrief.content.profiles.voice` keeps ``live`` empty until a profile is approved, so this
    reads ``fields``, which is the prompt's own numbers with any approved overrides applied. Comparing
    a proposal against ``live`` instead would make the first diff of every field look like a change
    from zero.
    """
    return {field: list(values) for field, values in profiles.voice(conn, name=name)["fields"].items()}


def sample(
    conn: sqlite3.Connection,
    *,
    since: str = "",
    until: str = "",
    name: str = profiles.DEFAULT_PROFILE,
    minimum_n: int = DEFAULT_MINIMUM_N,
) -> dict[str, Any]:
    """Every owner rewrite in the window, measured, with the current band beside each number.

    The return value is the whole evidential basis for a batch, and it is printed in the header: how
    many versions were read, how many were owner rewrites of something, how many pieces that covers,
    and per field how many moved and which way. A proposal the owner cannot trace back to a row count
    is a claim rather than a finding.
    """
    read = feedback.measured_versions(conn, since=since, until=until)
    pairs: list[Mapping[str, Any]] = [
        pair
        for pair in read["pairs"]
        if in_window(pair.get("created_at"), since, until)
    ]
    bands = current_bands(conn, name=name)
    per_field: dict[str, dict[str, Any]] = {}
    for field in profiles.FIELDS:
        owner_values: list[int] = []
        agent_values: list[int] = []
        items: set[str] = set()
        trims = expands = unchanged = outside = 0
        band = bands.get(field) or [0, 0]
        for pair in pairs:
            agent = int((pair.get("agent") or {}).get(field) or 0)
            owner = int((pair.get("owner") or {}).get(field) or 0)
            owner_values.append(owner)
            agent_values.append(agent)
            items.add(str(pair.get("item_id") or ""))
            delta = owner - agent
            if delta < 0:
                trims += 1
            elif delta > 0:
                expands += 1
            else:
                unchanged += 1
            if agent and not band[0] <= agent <= band[1]:
                outside += 1
        per_field[field] = {
            "n": len(owner_values),
            "pieces": len({item for item in items if item}),
            "owner_values": owner_values,
            "agent_values": agent_values,
            "owner_mean": _mean(owner_values),
            "agent_mean": _mean(agent_values),
            "trims": trims,
            "expands": expands,
            "unchanged": unchanged,
            "agent_outside_band": outside,
            "band": band,
            "low": percentile(owner_values, LOWER_QUANTILE),
            "high": percentile(owner_values, UPPER_QUANTILE),
            "unit": UNITS[field],
        }
    return {
        "window": {"since": _day(since), "until": _day(until)},
        "profile": name,
        "versions_read": int(read.get("versions_read") or 0),
        "items_read": int(read.get("items_read") or 0),
        "owner_versions": int(read.get("owner_versions") or 0),
        "pairs": len(pairs),
        # ``pairs`` above is the count the header prints; ``pair_rows`` is the windowed list itself,
        # which is what a proposal's evidence has to be built from. Both live here so a batch's numbers
        # and its evidence cannot drift apart by one of them filtering the window differently.
        "pair_rows": pairs,
        "pieces": len({str(pair.get("item_id") or "") for pair in pairs}),
        "unpaired": len(read.get("unpaired") or []),
        "measured": per_field,
        "bands": bands,
        "notes": sample_notes(per_field, since=since, until=until, minimum_n=minimum_n, pairs=len(pairs)),
    }


def sample_notes(
    per_field: Mapping[str, Mapping[str, Any]],
    *,
    since: str,
    until: str,
    minimum_n: int,
    pairs: int,
) -> list[str]:
    """What the sample can and cannot support, said before any proposal is made.

    The first line is the one that matters on a fresh machine: zero owner rewrites is not a small
    sample, it is a different situation, and it needs a sentence that says what would change it.

    ``n`` counts measurements (one per owner rewrite, so it is the same for every field), while
    ``trims + expands`` counts movements, which is what differs between fields. The most-edited field
    is therefore chosen on movements; saying it moved ``n`` times would be a category error.
    """
    parts = [f"since {since}" if since else "", f"until {until}" if until else ""]
    edge = " " + " ".join(part for part in parts if part) if any(parts) else " anywhere in the database"
    if not pairs:
        return [
            f"no owner rewrite of an agent version is stored{edge}, so there is nothing measured to"
            " learn from — the agent proposes nothing rather than guessing at the house style from the"
            " briefs it wrote itself"
        ]
    best = max(
        per_field,
        key=lambda field: (
            int(per_field[field]["trims"]) + int(per_field[field]["expands"]),
            int(per_field[field]["n"]),
        ),
    )
    stats = per_field[best]
    n = int(stats["n"])
    moves = int(stats["trims"]) + int(stats["expands"])
    pieces = int(stats["pieces"])
    label = profiles.FIELDS[best]["label"]
    if n < minimum_n or pieces < MINIMUM_PIECES:
        return [
            f"the most-edited field ({label}) moved {moves} time(s) across {pieces} piece(s) and is"
            f" measurable in {n} rewrite(s); a batch needs {minimum_n} measurements over at least"
            f" {MINIMUM_PIECES} pieces before it recommends a number (§19)"
        ]
    return [
        f"{pairs} owner rewrite(s) measured across {pieces} piece(s); the most-edited field is {label},"
        f" which moved {moves} time(s) in those {n} measurement(s)"
    ]


# --------------------------------------------------------------------------------------- band maths


def min_span(field: str) -> int:
    """The narrowest band a proposal may leave this field at, and why it is that number."""
    hard = profiles.FIELDS[field]["hard"]
    floor = 1 if field in COUNTED_FIELDS else 2
    return max(floor, int(round((int(hard[1]) - int(hard[0])) * MIN_SPAN_RATIO)))


def band_for(field: str, low: int, high: int) -> list[int]:
    """The tightest honest band around ``[low, high]``: at least :func:`min_span` wide, inside the hard span.

    Widening happens around the middle, so a proposal does not drift a band sideways merely because the
    owner's edits clustered at one end, and the hard span is a wall rather than a suggestion — a field
    is never proposed outside it.
    """
    hard = profiles.FIELDS[field]["hard"]
    lo, hi = int(low), int(high)
    if hi < lo:
        lo, hi = hi, lo
    span = max(min_span(field), hi - lo)
    mid = (lo + hi) / 2.0
    start = int(math.floor(mid - span / 2.0))
    end = start + span
    if start < int(hard[0]):
        start = int(hard[0])
        end = start + span
    if end > int(hard[1]):
        end = int(hard[1])
        start = max(int(hard[0]), end - span)
    return [start, end]


def gate(stats: Mapping[str, Any], *, field: str, minimum_n: int = DEFAULT_MINIMUM_N) -> str:
    """Why this field's measurements may not become a recommendation, or ``""`` when they may.

    The same order as :func:`lexbrief.analytics.reports.gate`, because the questions come in that
    order: is there enough, and is there anything to compare it against. The third question reports.py
    asks — is the number the platform's or somebody's recollection — is already answered here by
    construction, since only ``author='owner'`` versions are measured, so this gate has two checks.
    """
    label = profiles.FIELDS[field]["label"]
    n = int(stats.get("n") or 0)
    pieces = int(stats.get("pieces") or 0)
    if n == 0:
        return f"no stored rewrite of an agent version leaves {label} measurable"
    if n < minimum_n:
        return (
            f"{label} was measured in {n} owner rewrite(s) in this window, and a batch needs"
            f" {minimum_n} before it recommends a number (§19)"
        )
    if pieces < MINIMUM_PIECES:
        return (
            f"those {n} {label} measurements all come from one piece, so this is a careful measurement"
            f" of a single article rather than a house style; the gate wants {MINIMUM_PIECES}"
        )
    return ""


def memory_rows(
    conn: sqlite3.Connection, captured: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Every sentence in memory, including the ones a dry run only *would* store.

    :func:`propose` with ``apply=False`` has to answer the same question the run that follows it will,
    and capture is what makes a fresh verdict legible at all: reading only the rows already on disk would
    let a dry run promise a diff that the real run then withholds because of a sentence it wrote itself.
    Stored rows and pending entries are annotated by the same two functions, so the two cannot disagree
    about what a sentence names. A pending entry also carries the actor its capture will store, so a dry
    run attributes a sentence to the same person the real run will.
    """
    rows = feedback.list_rows(conn, limit=ALL_ROWS)
    for group in ("edits", "verdicts"):
        for entry in ((captured or {}).get(group) or {}).get("would_record") or []:
            body = str(entry.get("text") or "")
            rows.append(
                {
                    "feedback_id": entry.get("feedback_id"),
                    "item_id": entry.get("item_id"),
                    "kind": entry.get("kind") or group[:-1],
                    "actor": entry.get("actor") or "owner",
                    "text": body,
                    "applied": 0,
                    "created_at": str((entry.get("measured") or {}).get("at") or ""),
                    "fields": feedback.names_fields(body),
                    "direction": feedback.direction(body)["value"],
                }
            )
    return rows


def word_notes(
    conn: sqlite3.Connection,
    field: str,
    *,
    since: str = "",
    until: str = "",
    rows: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """What the owner's own sentences say about this field, and whether they agree with the numbers.

    Returns the matched phrases, the direction the words ask for, the sentences that name the field
    without a direction word (which corroborate the *subject* without claiming a move), and the
    feedback ids, so an approved diff can mark them acted on.

    Captured ``edit`` rows are skipped even though they name fields, because their text is a summary
    this code wrote from arithmetic: one line covers every field that moved, so "lead shortened, key
    points longer" would read as a direction contradiction about the body. A veto has to come from a
    sentence the owner typed — a note, or the reason they left on a rejection. Callers pass the rows from
    :func:`memory_rows` so a capture that has not been written yet is still read.

    Rows signed with one of :data:`lexbrief.content.profiles.AUTOMATION_ACTORS` are skipped for the same
    reason: the pipeline leaves transition reasons about its own errors, and a name taken from that list
    is not evidence that a person asked for something.
    """
    held = rows if rows is not None else feedback.list_rows(conn, limit=ALL_ROWS)
    hits: list[dict[str, Any]] = []
    for row in held:
        if str(row.get("kind") or "") == "edit":
            continue
        if field not in (row.get("fields") or {}):
            continue
        if not in_window(row.get("created_at"), since, until):
            continue
        who = str(row.get("actor") or "owner")
        if who.strip().casefold() in profiles.AUTOMATION_ACTORS:
            continue
        way = int(row.get("direction") or 0)
        hits.append(
            {
                "feedback_id": row.get("feedback_id"),
                "kind": row.get("kind"),
                "actor": who,
                "text": row.get("text"),
                "phrases": list((row.get("fields") or {}).get(field) or []),
                "direction": way,
            }
        )
    ways = {hit["direction"] for hit in hits if hit["direction"]}
    signed = sum(hit["direction"] for hit in hits)
    seen: dict[str, int] = {}
    for hit in hits:
        label = f'{hit["actor"]}: "{hit["text"]}"'
        seen[label] = seen.get(label, 0) + 1
    return {
        "hits": hits,
        "phrases": sorted({phrase for hit in hits for phrase in hit["phrases"]}),
        # A sign rather than a sum: three notes asking for less is the same direction as one, and
        # letting the magnitude through would read as a disagreement with a numeric -1.
        "direction": 0 if len(ways) > 1 else (1 if signed > 0 else -1 if signed < 0 else 0),
        "conflict": len(ways) > 1,
        # One label per distinct sentence plus how often it was said: the same reason left on six
        # rewrites is six measurements of one opinion, and printing it six times reads as six.
        "quotes": [
            label if count == 1 else f"{label} ×{count}"
            for label, count in list(seen.items())[:LIST_EXAMPLES]
        ],
    }


def target(
    field: str,
    stats: Mapping[str, Any],
    *,
    current: Sequence[int],
    words: Mapping[str, Any] | None = None,
    minimum_n: int = DEFAULT_MINIMUM_N,
) -> dict[str, Any]:
    """One field's verdict: ``propose`` with a band, or a held status with a reason.

    The band is the owner's own middle range (:data:`LOWER_QUANTILE` to :data:`UPPER_QUANTILE` of the
    values they left the field at), widened to :func:`min_span` and clipped to the hard span. Nothing
    outside that arithmetic sets the number: the model's own values appear in the reason as context —
    "the briefs they replaced averaged 14" — but never move the band, because the profile's job is to
    reach what the editor wants rather than to describe what the editor was handed.

    Four outcomes, and the distinction between the last three is the useful part: ``held`` means the
    evidence is thin, ``no_change`` means the profile is already right, ``conflict`` means the owner's
    sentences point against the numbers — or against each other — and should be read out rather than
    overruled by an arithmetic tie-break.
    """
    held = gate(stats, field=field, minimum_n=minimum_n)
    unit = UNITS[field]
    label = profiles.FIELDS[field]["label"]
    want = band_for(field, int(stats.get("low") or 0), int(stats.get("high") or 0))
    now = [int(current[0]), int(current[1])]
    if held:
        return {"status": "held", "reason": held, "band": want, "current": now, "basis": dict(stats)}

    direction = -1 if want[1] < now[1] else (1 if want[0] > now[0] else 0)
    spoken = int((words or {}).get("direction") or 0)
    # Two shapes of disagreement, and the second is the one that would otherwise slip through: when the
    # owner's own sentences ask for opposite things, there is no sign to compare the numbers against,
    # and a field with no readable opinion about it is not the same thing as a field nobody has
    # mentioned. Both are reported; neither is averaged.
    muddled = bool((words or {}).get("conflict")) and not spoken
    if direction and (muddled or (spoken and spoken != direction)):
        quote = "; ".join((words or {}).get("quotes") or []) or "a stored note"
        against = (
            "the stored sentences about it ask for opposite things"
            if muddled
            else f"a stored sentence about it asks for {'less' if spoken < 0 else 'more'}"
        )
        return {
            "status": "conflict",
            "band": want,
            "current": now,
            "basis": dict(stats),
            "words": dict(words or {}),
            "reason": (
                f"the numbers point one way and the owner's words the other: {label} would move to"
                f" {_num(want, unit)}, but {against} — {quote}. Reported rather than resolved: a"
                " tie-break here would be a guess about which of the two the owner meant"
            ),
        }

    if want == now:
        return {
            "status": "no_change",
            "band": want,
            "current": now,
            "basis": dict(stats),
            "words": dict(words or {}),
            "reason": (
                f"the profile already asks for exactly what the owner's {stats['n']} rewrite(s) settled"
                f" on ({_num(want, unit)}), so there is nothing to change"
            ),
        }

    moves = [
        f"{label}: {_span(now)} → {_num(want, unit)}",
        f"{stats['n']} owner rewrite(s) across {stats['pieces']} piece(s) settled it at"
        f" {_num([stats['low'], stats['high']], unit)} ({QUANTILE_WORD})",
    ]
    if stats.get("agent_values"):
        moves.append(
            f"the versions they replaced averaged {stats['agent_mean']} {unit},"
            f" {stats['agent_outside_band']} of them already outside the current band"
        )
    shifted = []
    if stats.get("trims"):
        shifted.append(f"shortened {stats['trims']}×")
    if stats.get("expands"):
        shifted.append(f"lengthened {stats['expands']}×")
    if stats.get("unchanged"):
        shifted.append(f"left alone {stats['unchanged']}×")
    if shifted:
        moves.append("the owner's edits " + ", ".join(shifted))
    phrases = list((words or {}).get("phrases") or [])
    if phrases:
        moves.append(
            "the owner's own words name it (" + ", ".join(f'"{phrase}"' for phrase in phrases) + ")"
        )
        if spoken and spoken == direction:
            moves.append("and ask for the same direction the numbers do")
    return {
        "status": "propose",
        "band": want,
        "current": now,
        "direction": direction,
        "basis": dict(stats),
        "words": dict(words or {}),
        "reason": "; ".join(moves),
    }


# -------------------------------------------------------------------------------------- proposing


def require_actor(actor: object, *, action: str) -> str:
    """The name a proposal goes under. Any non-empty name is allowed here, and only here.

    Proposing is what the automation is *for*, so this does not consult
    :data:`lexbrief.content.profiles.AUTOMATION_ACTORS` — :func:`lexbrief.content.profiles.require_actor`,
    which :func:`decide` calls, is the one that refuses them. A name is still required, because a row
    that says nobody wrote it cannot be explained later.
    """
    name = _text(actor)
    if not name:
        raise LearningError(
            f"{action} needs an actor name so the ledger says who proposed it", kind="no_actor"
        )
    return name[:60]


def _profile_id(conn: sqlite3.Connection, name: str) -> tuple[str, bool]:
    """The id proposals should point at, and whether a profile row already exists.

    The stored row wins when there is one, so the ledger lines up with what the panel shows. When
    there is none the id is still derived from the name, because ``profile_proposals.profile_id`` has
    no foreign key and the first approval — not the first proposal — is what creates the profile.
    """
    held = profiles.row(conn, name=name)
    if held:
        return str(held["profile_id"]), True
    return deterministic_id("prf", name), False


def _already_decided(
    conn: sqlite3.Connection, *, profile_id: str, field: str, to_value: Sequence[int]
) -> dict[str, Any] | None:
    """The newest decided proposal for this field, if it reached exactly this value."""
    row = conn.execute(
        "SELECT * FROM profile_proposals WHERE profile_id = ? AND field = ?"
        " AND status IN ('approved', 'rejected', 'reversed')"
        " ORDER BY COALESCE(NULLIF(decided_at, ''), created_at) DESC LIMIT 1",
        (profile_id, field),
    ).fetchone()
    if not row:
        return None
    held = dict(row)
    return held if _pair(held.get("to_value")) == [int(value) for value in to_value] else None


def _build(
    field: str,
    result: Mapping[str, Any],
    *,
    pairs: Sequence[Mapping[str, Any]],
    profile_id: str,
    batch_id: str,
    actor: str,
    minimum_n: int,
) -> dict[str, Any]:
    """Assemble one proposal row, including the evidence a reader needs to check the arithmetic.

    The edits are listed by item and version rather than by quoting the prose, because the owner can
    open ``v2`` and ``v3`` of the same item and see the change for themselves; the notes are quoted,
    because those exist only as sentences.
    """
    stats = result["basis"]
    evidence: list[dict[str, Any]] = [
        {
            "kind": "edit",
            # The id :func:`lexbrief.content.feedback.from_versions` mints for the same pair, so an
            # approval can mark the memory it acted on without searching the table for a match.
            "feedback_id": deterministic_id("fdb", "edit", pair["item_id"], pair["to_version"]),
            "item_id": pair["item_id"],
            "from_version": pair["from_version"],
            "to_version": pair["to_version"],
            "agent": int((pair.get("agent") or {}).get(field) or 0),
            "owner": int((pair.get("owner") or {}).get(field) or 0),
            "moved": int((pair.get("owner") or {}).get(field) or 0)
            - int((pair.get("agent") or {}).get(field) or 0),
            "at": str(pair.get("created_at") or ""),
        }
        for pair in pairs
        if field in (pair.get("owner") or {})
    ]
    for hit in (result.get("words") or {}).get("hits") or []:
        evidence.append(
            {
                "kind": "feedback",
                "feedback_id": hit.get("feedback_id"),
                "note_kind": hit.get("kind"),
                "actor": hit.get("actor"),
                "text": hit.get("text"),
                "phrases": list(hit.get("phrases") or []),
                "direction": int(hit.get("direction") or 0),
            }
        )
    moment = utc_now()
    return {
        "proposal_id": deterministic_id("prp", profile_id, batch_id, field),
        "profile_id": profile_id,
        "batch": batch_id,
        "field": field,
        "label": profiles.FIELDS[field]["label"],
        "unit": UNITS[field],
        "from": list(result["current"]),
        "to": list(result["band"]),
        "from_value": json.dumps(list(result["current"]), ensure_ascii=False),
        "to_value": json.dumps(list(result["band"]), ensure_ascii=False),
        "reason": str(result["reason"]),
        "evidence": evidence,
        "sample_size": int(stats["n"]),
        "minimum_n": int(minimum_n),
        "status": PROPOSED_STATUS,
        "actor": actor,
        "created_at": moment,
        "updated_at": moment,
        "detail": {
            "n": int(stats["n"]),
            "pieces": int(stats["pieces"]),
            "owner_mean": stats["owner_mean"],
            "agent_mean": stats["agent_mean"],
            "owner_values": list(stats["owner_values"]),
            "low": stats["low"],
            "high": stats["high"],
            "quantiles": [LOWER_QUANTILE, UPPER_QUANTILE],
            "trims": int(stats["trims"]),
            "expands": int(stats["expands"]),
            "unchanged": int(stats["unchanged"]),
            "agent_outside_band": int(stats["agent_outside_band"]),
            "min_span": min_span(field),
            "hard_span": list(profiles.FIELDS[field]["hard"]),
            "measured_by": profiles.FIELDS[field]["measured"],
            "rubric": profiles.FIELDS[field]["rubric"],
            "direction": int(result.get("direction") or 0),
        },
    }


def _store(conn: sqlite3.Connection, entry: Mapping[str, Any]) -> int:
    """Write one proposed row, replacing an earlier *proposed* row for the same field and batch only.

    ``UNIQUE (profile_id, batch, field)`` makes a second run a re-statement rather than a second
    opinion, and the status guard in the WHERE clause is what stops a fresh run from overwriting a diff
    the owner has already decided.
    """
    cursor = conn.execute(
        """
        INSERT INTO profile_proposals (
            proposal_id, profile_id, batch, field, from_value, to_value, reason, evidence_json,
            sample_size, minimum_n, status, actor, decided_at, applied_json, detail_json,
            created_at, updated_at, cost_inr
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '{}', ?, ?, ?, 0)
        ON CONFLICT (proposal_id) DO UPDATE SET
            from_value = excluded.from_value,
            to_value = excluded.to_value,
            reason = excluded.reason,
            evidence_json = excluded.evidence_json,
            sample_size = excluded.sample_size,
            minimum_n = excluded.minimum_n,
            detail_json = excluded.detail_json,
            updated_at = excluded.updated_at
        WHERE profile_proposals.status = 'proposed'
        """,
        (
            entry["proposal_id"],
            entry["profile_id"],
            entry["batch"],
            entry["field"],
            entry["from_value"],
            entry["to_value"],
            entry["reason"],
            json.dumps(entry["evidence"], ensure_ascii=False),
            int(entry["sample_size"]),
            int(entry["minimum_n"]),
            PROPOSED_STATUS,
            entry["actor"],
            json.dumps(entry["detail"], ensure_ascii=False),
            entry["created_at"],
            entry["updated_at"],
        ),
    )
    conn.commit()
    return 1 if cursor.rowcount else 0


def propose(
    conn: sqlite3.Connection,
    *,
    actor: str = DEFAULT_ACTOR,
    name: str = profiles.DEFAULT_PROFILE,
    minimum_n: int = DEFAULT_MINIMUM_N,
    since: str = "",
    until: str = "",
    apply: bool = True,
    batch_id: str = "",
) -> dict[str, Any]:
    """Measure the owner's edits and write one ``proposed`` row per field that should move.

    With ``apply=False`` nothing at all is written — no proposal rows and no captured feedback — and
    the return value is otherwise identical apart from ``written``, which is what the CLI's read verbs
    run.

    A field the owner has already refused is not asked again in the same terms: when the newest decided
    proposal for that field reached exactly this value, the run reports it as ``suppressed`` and quotes
    the date it was decided. Re-raising a refused change every morning is how an assistant becomes a
    nag, and a change genuinely worth repeating *is* repeated — by a later batch whose window moved the
    number.

    A batch with nothing to propose writes nothing. There is no proposal row to decide and the table has
    no batch-level row to hold the header, so an empty run is printed and logged rather than stored;
    inventing a sentinel row with a fake field name would put a lie in the ledger to record that the
    ledger is empty.
    """
    who = require_actor(actor, action="propose")
    want = max(1, int(minimum_n or DEFAULT_MINIMUM_N))
    data = sample(conn, since=since, until=until, name=name, minimum_n=want)
    bands = data["bands"]
    captured = feedback.capture(conn, actor=who, since=since, until=until, apply=apply)
    notes_rows = memory_rows(conn, captured)
    ident = batch_id or deterministic_id("bat", name, data["window"]["since"], data["window"]["until"], want)
    profile_id, exists = _profile_id(conn, name)

    proposals: list[dict[str, Any]] = []
    held: list[dict[str, Any]] = []
    written = 0
    for field in profiles.FIELDS:
        stats = data["measured"][field]
        words = word_notes(conn, field, since=since, until=until, rows=notes_rows)
        result = target(field, stats, current=bands[field], words=words, minimum_n=want)
        if result["status"] != "propose":
            held.append(
                {
                    "field": field,
                    "label": profiles.FIELDS[field]["label"],
                    "status": result["status"],
                    "reason": result["reason"],
                    "n": int(stats["n"]),
                    "pieces": int(stats["pieces"]),
                    "band": result.get("band") or [],
                    "current": result.get("current") or bands[field],
                    "quotes": words.get("quotes") or [],
                }
            )
            continue
        prior = _already_decided(conn, profile_id=profile_id, field=field, to_value=result["band"])
        if prior:
            held.append(
                {
                    "field": field,
                    "label": profiles.FIELDS[field]["label"],
                    "status": "suppressed",
                    "reason": (
                        f"this exact change to {_num(result['band'], UNITS[field])}"
                        f" was already {prior['status']} on"
                        f" {_day(prior.get('decided_at') or prior.get('created_at'))}"
                        f" ({prior['proposal_id']}); reported rather than asked for again"
                    ),
                    "n": int(stats["n"]),
                    "pieces": int(stats["pieces"]),
                    "band": result["band"],
                    "current": bands[field],
                    "quotes": words.get("quotes") or [],
                }
            )
            continue
        proposals.append(
            _build(
                field,
                result,
                pairs=data["pair_rows"],
                profile_id=profile_id,
                batch_id=ident,
                actor=who,
                minimum_n=want,
            )
        )

    context = {
        "window": data["window"],
        "minimum_n": want,
        "counts": {
            key: data[key]
            for key in ("versions_read", "items_read", "owner_versions", "pairs", "pieces", "unpaired")
        },
        "notes": data["notes"],
        "side_effects": profiles.watch_out(conn, {entry["field"]: entry["to"] for entry in proposals}),
        "held": held,
    }
    for entry in proposals:
        entry["detail"]["context"] = context
        if apply:
            written += _store(conn, entry)

    empty = "" if proposals else why_nothing(held, data, minimum_n=want)
    return {
        "batch": ident,
        "profile_id": profile_id,
        "profile_row_exists": exists,
        "name": name,
        "actor": who,
        "apply": bool(apply),
        "window": data["window"],
        "minimum_n": want,
        "sample": data,
        "capture": captured,
        "proposals": proposals,
        "held": held,
        "side_effects": context["side_effects"],
        "empty_reason": empty,
        "written": written,
        "generated_at": utc_now(),
    }


def why_nothing(held: Sequence[Mapping[str, Any]], data: Mapping[str, Any], *, minimum_n: int) -> str:
    """One sentence saying why a batch holds nothing, in the voice of the evidence rather than an error."""
    if not int(data.get("pairs") or 0):
        return (
            "nothing to propose: the database holds no owner rewrite of an agent version, so the house"
            " style has not been demonstrated anywhere this code can measure. Editing a brief in the"
            " panel — which stores a version authored by the owner — is what creates the evidence"
        )
    statuses = {str(entry["status"]) for entry in held}
    if statuses == {"held"}:
        return (
            f"nothing to propose: every field is measurable in fewer than {minimum_n} owner rewrite(s)"
            " in this window, or only within one piece, so the measurements are real and the sample is"
            " thin (§19)"
        )
    if statuses == {"no_change"}:
        return "nothing to propose: the profile already asks for what the owner's rewrites settled on"
    return "nothing to propose: " + ", ".join(
        f"{entry['label']} is {entry['status']}" for entry in held
    )


# ------------------------------------------------------------------------------------ the ledger


def diffs(
    conn: sqlite3.Connection,
    *,
    batch_id: str = "",
    status: str = "",
    name: str = profiles.DEFAULT_PROFILE,
    profile_bound: bool = True,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Stored proposals, newest batch first, with the numbers behind each one put back together.

    Reads whatever is in ``profile_proposals`` — this module's output, an earlier run's, or nothing at
    all — so a dashboard can show the queue on a machine where the learner has never been run.
    ``limit=0`` means every row, and the caller asking for a history dump is the only one that should.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'profile_proposals' LIMIT 1"
    ).fetchone():
        return []
    sql = "SELECT * FROM profile_proposals WHERE 1 = 1"
    args: list[Any] = []
    if batch_id:
        sql += " AND batch = ?"
        args.append(batch_id)
    if status:
        if status not in STATUSES:
            raise LearningError(
                f"a proposal is {' or '.join(STATUSES)}, not {status!r}", kind="bad_status"
            )
        sql += " AND status = ?"
        args.append(status)
    if name and profile_bound and not batch_id:
        held = profiles.row(conn, name=name)
        sql += " AND profile_id IN (?, ?)"
        args.append(str(held.get("profile_id") or deterministic_id("prf", name)))
        args.append(deterministic_id("prf", name))
    sql += " ORDER BY created_at DESC, field"
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    out: list[dict[str, Any]] = []
    for found in conn.execute(sql, args).fetchall():
        row = dict(found)
        row["from"] = _pair(row.get("from_value"))
        row["to"] = _pair(row.get("to_value"))
        row["evidence"] = _loads(row.get("evidence_json"), [])
        row["applied"] = _loads(row.get("applied_json"), {})
        row["detail"] = _loads(row.get("detail_json"), {})
        key = str(row.get("field") or "")
        row["label"] = (
            profiles.FIELDS[key]["label"] if key in profiles.FIELDS else key or "?"
        )
        row["unit"] = UNITS.get(key, "")
        out.append(row)
    return out


def batch(conn: sqlite3.Connection, batch_id: str) -> dict[str, Any]:
    """One stored batch as a single object: its diffs, and the context the first row carried.

    Every row of a batch holds the same ``detail.context``, which is duplication by choice: the table
    has no batch row, the window and the withheld fields are what make a diff legible months later, and
    a few kilobytes of repeated JSON is a better trade than a header nobody can read back.
    """
    rows = diffs(conn, batch_id=batch_id, limit=ALL_ROWS)
    context: dict[str, Any] = {}
    if rows:
        context = dict((rows[0].get("detail") or {}).get("context") or {})
    return {
        "batch": batch_id,
        "name": _name_for(conn, str(rows[0].get("profile_id"))) if rows else profiles.DEFAULT_PROFILE,
        "proposals": [row for row in rows if row.get("status") == PROPOSED_STATUS],
        "decided": [row for row in rows if row.get("status") != PROPOSED_STATUS],
        "held": context.get("held") or [],
        "side_effects": context.get("side_effects") or [],
        "window": context.get("window") or {},
        "minimum_n": int(context.get("minimum_n") or DEFAULT_MINIMUM_N),
        "empty_reason": "" if rows else "this batch id has no stored diffs",
        "sample": {"notes": context.get("notes") or [], **(context.get("counts") or {})},
        "generated_at": str(rows[0].get("created_at")) if rows else "",
        "rows": rows,
    }


def latest_batch(conn: sqlite3.Connection, *, name: str = profiles.DEFAULT_PROFILE) -> str:
    """The batch id of the most recent proposals, or ``""`` when there are none."""
    rows = diffs(conn, name=name, limit=1)
    return str(rows[0].get("batch") or "") if rows else ""


# -------------------------------------------------------------------------------------- deciding


def require_verdict(verdict: object) -> str:
    word = _text(verdict).casefold().replace(" ", "-")
    word = VERDICT_ALIASES.get(word, word)
    if word not in VERDICTS:
        raise LearningError(
            f"a diff can be {' or '.join(sorted(VERDICTS))}, not {verdict!r}", kind="bad_verdict"
        )
    return word


def require_human(actor: object, *, action: str) -> str:
    """A decision has to be signed by somebody who is not the automation.

    The rule itself lives in :mod:`lexbrief.content.profiles` so the profile and the proposal ledger
    cannot drift apart; this wrapper only turns its refusal into an analytics-shaped error for the CLI.
    """
    try:
        return profiles.require_actor(actor, action=action)
    except profiles.ProfileError as exc:
        raise LearningError(str(exc), kind=exc.kind) from exc


def applied_since(
    conn: sqlite3.Connection, *, profile_id: str, field: str, row: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Other approved diffs for the same field decided at or after this one.

    Compared inclusively and with the row itself excluded, because two approvals in the same second are
    indistinguishable and the question being asked is irreversible-ish: "is this still the change the
    house is running?" When in doubt this refuses, and the owner can answer it by proposing the number
    they now want.
    """
    rows = conn.execute(
        "SELECT * FROM profile_proposals WHERE profile_id = ? AND field = ? AND status = 'approved'"
        " AND proposal_id <> ? AND COALESCE(NULLIF(decided_at, ''), created_at) >= ?",
        (profile_id, field, str(row.get("proposal_id") or ""), str(row.get("decided_at") or "")),
    ).fetchall()
    return [dict(row) for row in rows]


def decide(
    conn: sqlite3.Connection,
    proposal_id: str,
    verdict: str,
    *,
    actor: str,
    reason: str = "",
    mark_feedback: bool = True,
) -> dict[str, Any]:
    """The owner's answer to one diff: approve it, reject it, or put the old number back.

    ``approve`` writes the profile through :func:`lexbrief.content.profiles.set_fields` — the only path
    in the codebase that can make a voice live — and stores that call's before/after in
    ``applied_json``, so the ledger records what actually happened rather than what was asked for.
    ``reject`` changes the proposal's status and nothing else. ``reverse`` reads ``from_value`` off the
    row rather than recomputing anything, which is the whole reason the column exists: a reversal six
    months later puts back the number the profile held then, even if the registry's defaults have since
    been edited.

    No branch of this function writes ``content_items`` or ``content_versions``. Approved articles are
    never rewritten; what changes is the next brief the generator is asked to write.
    """
    word = require_verdict(verdict)
    who = require_human(actor, action=word)
    row = conn.execute(
        "SELECT * FROM profile_proposals WHERE proposal_id = ?", (proposal_id,)
    ).fetchone()
    if not row:
        raise LearningError(f"no proposal {proposal_id}", kind="unknown_id")
    held = dict(row)
    status = str(held.get("status") or PROPOSED_STATUS)
    field = str(held.get("field") or "")
    if field not in profiles.FIELDS:
        raise LearningError(
            f"proposal {proposal_id} is about {field!r}, which this build's profile no longer owns",
            kind="unknown_field",
        )
    if word in ("approve", "reject") and status != PROPOSED_STATUS:
        raise LearningError(
            f"{proposal_id} is already {status}, so it cannot be {VERDICTS[word]} again — run propose"
            " again to ask about this field with the current evidence",
            kind="already_decided",
        )
    if word == "reverse":
        if status != "approved":
            raise LearningError(
                f"{proposal_id} is {status}, so there is nothing to reverse: reversing undoes a change"
                " that was actually approved",
                kind="nothing_to_reverse",
            )
        later = applied_since(
            conn, profile_id=str(held["profile_id"]), field=field, row=held
        )
        if later:
            raise LearningError(
                f"{field} was approved again after this diff ({later[0]['proposal_id']} on"
                f" {_day(later[0].get('decided_at'))}); reversing this one would overwrite the later"
                " decision, so propose the number you want now instead",
                kind="superseded",
            )

    profile_name = _name_for(conn, str(held.get("profile_id") or ""))
    moment = utc_now()
    applied: dict[str, Any] = {}
    if word == "approve":
        try:
            applied = profiles.set_fields(
                conn,
                {field: _pair(held.get("to_value"))},
                actor=who,
                name=profile_name,
                reason=_text(reason or held.get("reason"))[:900],
                batch=str(held.get("batch") or ""),
            )
        except profiles.ProfileError as exc:
            raise LearningError(str(exc), kind=exc.kind) from exc
    elif word == "reverse":
        try:
            applied = profiles.restore(
                conn,
                field,
                _pair(held.get("from_value")),
                actor=who,
                name=profile_name,
                reason=_text(reason or f"reversed {proposal_id}")[:900],
                batch=str(held.get("batch") or ""),
            )
        except profiles.ProfileError as exc:
            raise LearningError(str(exc), kind=exc.kind) from exc

    detail = _loads(held.get("detail_json"), {})
    if not isinstance(detail, dict):
        detail = {}
    detail["decision"] = {
        "verdict": word,
        "actor": who,
        "reason": _text(reason),
        "at": moment,
        "was_status": status,
    }
    conn.execute(
        "UPDATE profile_proposals SET status = ?, actor = ?, decided_at = ?, updated_at = ?,"
        " applied_json = ?, detail_json = ? WHERE proposal_id = ?",
        (
            VERDICTS[word],
            who,
            moment,
            moment,
            json.dumps(applied, ensure_ascii=False),
            json.dumps(detail, ensure_ascii=False),
            proposal_id,
        ),
    )
    conn.commit()
    marked = _mark_feedback(conn, held, actor=who) if (mark_feedback and word == "approve") else 0
    return {
        "proposal_id": proposal_id,
        "verdict": word,
        "status": VERDICTS[word],
        "field": field,
        "label": profiles.FIELDS[field]["label"],
        "unit": UNITS[field],
        "from": _pair(held.get("from_value")),
        "to": _pair(held.get("to_value")),
        "actor": who,
        "reason": _text(reason),
        "applied": applied,
        "feedback_marked": marked,
        "decided_at": moment,
        "profile": profile_name,
        "row": dict(
            conn.execute(
                "SELECT * FROM profile_proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
        ),
    }


def decide_many(
    conn: sqlite3.Connection,
    proposal_ids: Iterable[str],
    verdict: str,
    *,
    actor: str,
    reason: str = "",
) -> dict[str, Any]:
    """Several diffs, decided one at a time in the order given.

    Deliberately a loop rather than one bulk write. The plan's reason for a row per field is that an
    owner may accept a tighter title rule and refuse a longer lead in the same breath, so a bulk path
    that stopped at the first refusal would half-apply a batch — instead each decision commits on its
    own, and the summary says which ones went through and which one did not.
    """
    done: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for proposal_id in proposal_ids:
        try:
            done.append(decide(conn, str(proposal_id), verdict, actor=actor, reason=reason))
        except LearningError as exc:
            failures.append({"proposal_id": str(proposal_id), "error": str(exc), "kind": exc.kind})
            break
    return {
        "verdict": verdict,
        "decided": len(done),
        "results": done,
        "failed": failures,
        "stopped_early": bool(failures),
    }


def _name_for(conn: sqlite3.Connection, profile_id: str) -> str:
    """The profile name a stored proposal belongs to, falling back to the house name."""
    held = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'editorial_profiles' LIMIT 1"
    ).fetchone()
    if not held:
        return profiles.DEFAULT_PROFILE
    row = conn.execute(
        "SELECT name FROM editorial_profiles WHERE profile_id = ?", (profile_id,)
    ).fetchone()
    return str(dict(row or {}).get("name") or profiles.DEFAULT_PROFILE)


def _mark_feedback(conn: sqlite3.Connection, row: Mapping[str, Any], *, actor: str) -> int:
    """Say that the memory a diff rested on has been acted on.

    Only approval does this. Rejecting a diff leaves the feedback sitting there unread, which is the
    true state of affairs and the one a later batch should still see.

    A typed note is marked as soon as the diff it fed is approved, because a note is about one field.
    An owner rewrite is not: the same rewrite is evidence in every field's diff, so it is marked only
    once no still-``proposed`` diff cites it — otherwise approving the headline would claim the lead
    edit had been dealt with while the lead proposal that rests on it is still open.
    """
    evidence = [
        entry
        for entry in (_loads(row.get("evidence_json"), []) or [])
        if isinstance(entry, Mapping) and entry.get("feedback_id")
    ]
    if not evidence:
        return 0
    still_open: set[str] = set()
    if any(entry.get("kind") == "edit" for entry in evidence):
        for other in conn.execute(
            "SELECT evidence_json FROM profile_proposals"
            " WHERE status = 'proposed' AND proposal_id <> ?",
            (str(row.get("proposal_id") or ""),),
        ).fetchall():
            for entry in _loads(dict(other).get("evidence_json"), []) or []:
                if isinstance(entry, Mapping) and entry.get("kind") == "edit":
                    still_open.add(str(entry.get("feedback_id") or ""))
    marked = 0
    for entry in evidence:
        ident = str(entry.get("feedback_id") or "")
        if entry.get("kind") == "edit" and ident in still_open:
            continue
        found = conn.execute(
            "SELECT feedback_id FROM editorial_feedback WHERE feedback_id = ? AND applied = 0",
            (ident,),
        ).fetchone()
        if not found:
            continue
        feedback.mark_applied(conn, ident, actor=actor, applied=True)
        marked += 1
    return marked


# --------------------------------------------------------------------------------------- printing


def _span(pair: Sequence[int]) -> str:
    """``[4, 16]`` as ``4-16`` and ``[30, 30]`` as ``30`` — a range whose ends meet is a number.

    The owner's rewrites often land on one value, and "settled it at 30-30 words" reads like a
    typographical error rather than like agreement.
    """
    values = [int(value) for value in pair]
    if len(values) != 2:
        return " ".join(str(value) for value in values) or "?"
    return str(values[0]) if values[0] == values[1] else f"{values[0]}-{values[1]}"


def _num(pair: Sequence[int], unit: str) -> str:
    numbers = _span(pair)
    return f"{numbers} {unit}" if unit else numbers


def _shown(items: Sequence[str]) -> str:
    if len(items) <= LIST_EXAMPLES:
        return ", ".join(items)
    return ", ".join(items[:LIST_EXAMPLES]) + f" (+{len(items) - LIST_EXAMPLES} more)"


def diff_lines(entry: Mapping[str, Any]) -> list[str]:
    """One diff, readable top to bottom: the move, the arithmetic, the evidence, what the rubric does."""
    field = str(entry.get("field") or "")
    label = str(entry.get("label") or profiles.FIELDS.get(field, {}).get("label") or field)
    unit = str(entry.get("unit") or UNITS.get(field, ""))
    detail = entry.get("detail") or {}
    evidence = [item for item in (entry.get("evidence") or []) if isinstance(item, Mapping)]
    edits = [item for item in evidence if item.get("kind") == "edit"]
    notes = [item for item in evidence if item.get("kind") == "feedback"]
    lines = [
        f"  {label}: {_num(entry.get('from') or [], unit)} → {_num(entry.get('to') or [], unit)}"
        f"   [{entry.get('proposal_id')}]",
        f"    why: {entry.get('reason')}",
        f"    basis: {detail.get('n', entry.get('sample_size', 0))} measured rewrite(s) over"
        f" {detail.get('pieces', '?')} piece(s); owner left {sorted(detail.get('owner_values') or [])}"
        f" {unit}, averaging {detail.get('owner_mean')} where the agent averaged"
        f" {detail.get('agent_mean')}; the band was kept no narrower than {detail.get('min_span')}"
        f" and inside the hard span {detail.get('hard_span')}",
        f"    measured by: {detail.get('measured_by', 'not recorded')}",
    ]
    if edits:
        shown = [
            f"{str(item.get('item_id'))[:12]} v{item.get('from_version')}→v{item.get('to_version')}"
            f" ({item.get('agent')}→{item.get('owner')} {unit})"
            for item in edits[:LIST_EXAMPLES]
        ]
        tail = f" — {len(edits)} rewrite(s) in all" if len(edits) > LIST_EXAMPLES else ""
        lines.append(f"    edits: {_shown(shown)}{tail}")
    for note in notes[:LIST_EXAMPLES]:
        named = ", ".join(f'"{phrase}"' for phrase in (note.get("phrases") or [])) or "no phrase"
        lines.append(f"    your words: {note.get('actor')}: \"{note.get('text')}\" (matched {named})")
    if len(notes) > LIST_EXAMPLES:
        lines.append(f"    your words: {len(notes)} stored notes point at this field")
    if detail.get("rubric"):
        lines.append(f"    the rubric does this with it: {detail['rubric']}")
    return lines


def render(result: Mapping[str, Any]) -> list[str]:
    """A batch as a person reads it — including a batch that proposes nothing.

    ``result`` is either a :func:`propose` return value or a :func:`batch` read back from the ledger;
    both carry ``proposals``, ``held``, ``window``, ``sample`` and ``side_effects``, and what one of them
    lacks the other stores, so the two print the same way.
    """
    proposals = list(result.get("proposals") or [])
    held = list(result.get("held") or [])
    data = result.get("sample") or {}
    window = result.get("window") or {}
    span = " → ".join(
        value for value in (window.get("since") or "earliest", window.get("until") or "latest")
    )
    out = [
        f"Editorial profile diff batch {result.get('batch') or '(not stored)'}",
        f"  profile: {result.get('name') or profiles.DEFAULT_PROFILE}"
        f"   window: {span}   minimum n: {result.get('minimum_n', DEFAULT_MINIMUM_N)}",
        f"  read: {data.get('versions_read', '?')} stored version(s) over"
        f" {data.get('items_read', '?')} item(s); {data.get('pairs', len(proposals))} of them are owner"
        f" rewrites of an agent version, across {data.get('pieces', '?')} piece(s)",
    ]
    for note in data.get("notes") or []:
        out.append(f"  sample: {note}")
    if result.get("capture"):
        captured = result["capture"]
        out.append(
            f"  memory: {int((captured.get('edits') or {}).get('recorded') or 0)} edit row(s) and"
            f" {int((captured.get('verdicts') or {}).get('recorded') or 0)} verdict row(s) captured"
            f"{'' if captured.get('apply') else ' (dry run — nothing written)'}"
        )
    out.append("")
    if not proposals:
        out.append(f"Nothing to approve. {result.get('empty_reason') or 'no field cleared the gates'}")
        out.append("")
    else:
        out.append(f"{len(proposals)} field(s) the evidence supports changing:")
        out.append("")
        for entry in proposals:
            out.extend(diff_lines(entry))
            out.append("")
    if held:
        out.append(f"{len(held)} field(s) read and not recommended:")
        for entry in held:
            out.append(
                f"  {entry.get('label', entry.get('field'))} [{entry.get('status')}]:"
                f" {entry.get('reason')}"
            )
        out.append("")
    if result.get("side_effects"):
        out.append("If these are approved:")
        for line in result["side_effects"]:
            out.append(f"  - {line}")
        out.append("")
    out.append(
        "Nothing is live yet: approving a diff is what writes the profile, and a profile changes the"
        " next brief's prompt — never a stored or published article."
    )
    if proposals:
        out.append(
            "  decide per diff: analytics.cmd approve <proposal_id> · reject <proposal_id>"
            " · reverse <proposal_id>"
        )
    return out


def markdown(result: Mapping[str, Any]) -> str:
    """The same content as Markdown, for the panel and for pasting into a review note."""
    lines: list[str] = []
    for index, line in enumerate(render(result)):
        stripped = line.strip()
        if not line:
            lines.append("")
        elif index == 0:
            lines.append(f"# {stripped}")
        elif not line.startswith(" ") and stripped.endswith(":"):
            lines.append(f"## {stripped}")
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def explain(conn: sqlite3.Connection, *, name: str = profiles.DEFAULT_PROFILE) -> list[str]:
    """A short answer to "has this agent learned anything, and does it control anything?"

    Two facts come before any diff: whether there is evidence at all, and whether a profile is live or
    the numbers are still the prompt's own. On this machine the honest answer to the first is usually
    zero rewrites — no brief has been overwritten in the panel — and saying so plainly beats printing an
    empty table.
    """
    data = sample(conn, name=name)
    live = profiles.voice(conn, name=name)
    rows = diffs(conn, name=name, limit=ALL_ROWS)
    waiting = [row for row in rows if row.get("status") == PROPOSED_STATUS]
    out = [
        f"evidence: {data['pairs']} owner rewrite(s) across {data['pieces']} piece(s)"
        f" ({data['owner_versions']} owner version(s) of {data['versions_read']} stored)",
        f"profile: {live['source']}",
        f"{len(waiting)} diff(s) waiting for a decision"
        if waiting
        else "no diff is waiting for a decision",
    ]
    for note in data["notes"]:
        out.append(f"  {note}")
    for row in waiting[:LIST_EXAMPLES]:
        out.append(
            f"  {row['label']}: {_num(row['from'], row['unit'])} →"
            f" {_num(row['to'], row['unit'])}   [{row['proposal_id']}]"
        )
    if len(waiting) > LIST_EXAMPLES:
        out.append(f"  +{len(waiting) - LIST_EXAMPLES} more in batch {rows[0]['batch']}")
    memory = feedback.counts(conn)
    out.append(
        f"memory: {memory['total']} feedback row(s)"
        + (
            " — " + ", ".join(f"{kind} {n}" for kind, n in memory["by_kind"].items())
            if memory["by_kind"]
            else ""
        )
    )
    return out


def summary(conn: sqlite3.Connection, *, name: str = profiles.DEFAULT_PROFILE) -> dict[str, Any]:
    """The same facts as data, for the status command and the dashboard."""
    data = sample(conn, name=name)
    rows = diffs(conn, name=name, limit=ALL_ROWS)
    by_status: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status"))
        by_status[key] = by_status.get(key, 0) + 1
    live = profiles.voice(conn, name=name)
    return {
        "pairs": int(data["pairs"]),
        "pieces": int(data["pieces"]),
        "owner_versions": int(data["owner_versions"]),
        "versions_read": int(data["versions_read"]),
        "proposals": len(rows),
        "waiting": by_status.get(PROPOSED_STATUS, 0),
        "by_status": by_status,
        "batch": str(rows[0].get("batch")) if rows else "",
        "profile_source": str(live["source"]),
        "profile_changed": sorted(live["changed"]),
        "fields_ready": [
            field
            for field, stats in data["measured"].items()
            if not gate(stats, field=field, minimum_n=DEFAULT_MINIMUM_N)
        ],
        "memory": feedback.counts(conn),
        "minimum_n": DEFAULT_MINIMUM_N,
        "minimum_pieces": MINIMUM_PIECES,
        "cost_inr": 0,
    }


def check_contract(*, statuses: Sequence[str] = STATUSES) -> list[str]:
    """Whether this module's tables still describe ``profile_proposals`` honestly. Returns problems."""
    owned = list(profiles.FIELDS)
    problems: list[str] = []
    missing = [field for field in owned if field not in UNITS]
    if missing:
        problems.append("no unit printed for " + ", ".join(missing))
    extra = [field for field in UNITS if field not in owned]
    if extra:
        problems.append("a unit is defined for a field the profile does not own: " + ", ".join(extra))
    unmeasured = [field for field in owned if field not in feedback.MEASURES]
    if unmeasured:
        problems.append("nothing measures " + ", ".join(unmeasured))
    unknown = [field for field in COUNTED_FIELDS if field not in owned]
    if unknown:
        problems.append("counted-field list names a field the profile does not own: " + ", ".join(unknown))
    if set(VERDICTS.values()) - set(statuses):
        problems.append(
            "a verdict writes a status the table does not allow: "
            + ", ".join(sorted(set(VERDICTS.values()) - set(statuses)))
        )
    return problems
