"""The house style as a row the owner approves, not a number baked into the prompt.

``editorial_profiles`` and ``profile_proposals`` arrived with schema v5 with no code in front of
them, so "the lead is too long again" had nowhere to be written down: the brief's numbers existed
only as literals inside :func:`lexbrief.ai.prompts.brief_prompt`, which meant the only way to change
the house style was to edit a Python file and hope the next prompt version was bumped to match. This
module is the storage half of that. :mod:`lexbrief.analytics.learning` is the half that proposes
changes; the split matters, because one is a fact about the database and the other is an opinion
about the writing, and only the first is allowed to be an owner's decision.

Five rules this module exists to enforce

* **Automation may propose; it may not approve.** :data:`AUTOMATION_ACTORS` lists the names an agent
  or a script may write under, and every write that makes a profile *live* refuses them. This is the
  plan's own words — "``editorial_profiles`` where automation may only write ``proposed``, never
  ``approved``" — turned into a check that fails loudly rather than a comment that gets forgotten.
* **A field is a range of whole numbers with a hard span.** Each entry in :data:`FIELDS` carries both
  the default the prompt uses today and the outer limit an owner may set, so a typo cannot put the
  lead at 3,000 words. Values outside the span are refused with the span printed, never clamped
  silently.
* **One number is derived, not owned.** ``acceptable_words`` is the tolerance band the generator and
  the evaluator use to decide whether a draft is worth a repair call, and it is
  :data:`ACCEPTABLE_PAD` around ``body_words``. Letting it be set independently produces a profile
  whose prompt says 300-450 and whose repair trigger says something else.
* **An approval never touches stored content.** Nothing in this file writes ``content_items`` or
  ``content_versions``. A profile changes the next brief's prompt; the published ones keep the words
  the owner approved at the time. That is the plan's "approved articles are never rewritten", and it
  is why :func:`set_fields` reports what changed *forward*, never what it edited *back*.
* **The rubric stays where it is.** :data:`FIELDS` records what :mod:`lexbrief.evaluation` does with
  each number, including the two places it hardcodes its own target instead of reading the threshold.
  The golden set is deliberately not rewritten here: a yardstick that moves with the style being
  judged measures nothing. :func:`golden_fragment` prints the numbers if the owner decides to raise
  the yardstick on purpose.

Field names are the same strings :data:`lexbrief.evaluation.DEFAULT_THRESHOLDS` uses, so one profile
can be read by the prompt, the report and the golden file without a translation table to get wrong.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Mapping

from lexbrief.storage.repo import utc_now

#: The profile every generator call reads unless another name is asked for. One profile per machine:
#: this is a single-operator build, and a second profile would need a caller that knows which one it
#: wants — nothing here does, so a second name is stored data with no way to select it honestly.
DEFAULT_PROFILE = "house-style"

#: Names that may not turn a proposal into the house style. Anything able to run this code can pick
#: one of these strings, so the list is a guard against the automation approving its own suggestion,
#: not against a determined owner — an owner can simply type their own name, which is the point.
#: The list is the vocabulary this build actually writes with: ``pipeline`` and ``backfill`` are the
#: actors :mod:`lexbrief.storage.repo` and :mod:`lexbrief.content.backfill` stamp on their rows, and
#: ``cli`` is what an unlabelled script call leaves behind, so all three are programs and not people.
AUTOMATION_ACTORS: frozenset[str] = frozenset(
    {
        "",
        "agent",
        "auto",
        "automatic",
        "backfill",
        "cli",
        "learning-agent",
        "lexbrief",
        "model",
        "orchestrator",
        "pipeline",
        "system",
        "unknown",
    }
)

#: The two states ``editorial_profiles.status`` uses. ``proposed`` means the row exists and changes
#: nothing; ``approved`` means the generator reads it. ``rejected`` is recorded on the *proposal*, not
#: on a profile: a profile is a living document, and its history is the proposals table.
STATUSES: tuple[str, ...] = ("proposed", "approved")

#: ``body_words`` plus this pad is ``acceptable_words`` — today 300-450 becomes 280-550, which is
#: exactly what ``lexbrief.ai.generator`` and ``DEFAULT_THRESHOLDS`` already use.
ACCEPTABLE_PAD: tuple[int, int] = (-20, 100)

#: The derived field, kept out of :data:`FIELDS` so it cannot be set.
DERIVED_FIELD = "acceptable_words"


class ProfileError(RuntimeError):
    """A profile action this build refuses.

    ``kind`` separates a bad word (``unknown_field``) from a bad number (``bad_value``) from a
    permission that the automation does not have (``not_the_owner``), so the CLI can exit 2 on the
    first two and 1 on the rest without reading its own prose.
    """

    kind = "profile_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


def _field(
    *,
    label: str,
    meaning: str,
    default: tuple[int, int],
    hard: tuple[int, int],
    prompt: str,
    rubric: str,
    measured: str,
) -> dict[str, Any]:
    return {
        "label": label,
        "meaning": meaning,
        "default": [int(default[0]), int(default[1])],
        "hard": [int(hard[0]), int(hard[1])],
        "prompt": prompt,
        "rubric": rubric,
        "measured": measured,
    }


#: The knobs a voice profile owns, in the order they print. Every one of them is (a) rendered into
#: the brief prompt, (b) measurable from a stored version, and (c) expressed as a whole-number range —
#: because a proposal the code cannot both *ask for* and *check* is a mood, not a diff.
FIELDS: dict[str, dict[str, Any]] = {
    "headline_words": _field(
        label="headline length",
        meaning="how long the headline may be, in words",
        default=(4, 16),
        hard=(2, 30),
        prompt='the "headline" budget',
        rubric="evaluation flags headline_words_warn/fail outside this range (2 words of warning pad)",
        measured="words in content_versions.headline",
    ),
    "lead_words": _field(
        label="lead length",
        meaning="how long the lead may be, in words",
        default=(35, 60),
        hard=(10, 160),
        prompt='the "lead" budget',
        rubric="evaluation flags lead_words_warn/fail (10 words of warning pad)",
        measured="words in content_versions.lead",
    ),
    "lead_sentences": _field(
        label="lead sentences",
        meaning="how many sentences the lead may run to",
        default=(1, 2),
        hard=(1, 5),
        prompt='the "lead" sentence count',
        rubric=(
            "evaluation hardcodes >2 as lead_too_many_sentences, so raising this ceiling changes the"
            " prompt before it changes the score"
        ),
        measured="sentence ends in content_versions.lead",
    ),
    "body_words": _field(
        label="body length",
        meaning="the total the lead, what_happened and why_it_matters must add up to",
        default=(300, 450),
        hard=(120, 1200),
        prompt="the 300-450 word instruction in the system line and the brief prompt",
        rubric="evaluation flags body_words_warn/fail against this range",
        measured="words in lead + what_happened + why_it_matters, from content_versions",
    ),
    "what_happened_words": _field(
        label="what_happened length",
        meaning="the word budget for the middle section",
        default=(180, 280),
        hard=(60, 900),
        prompt='the "what_happened" budget',
        rubric="evaluation flags what_happened_words_warn/fail (40 words of warning pad)",
        measured="words in content_versions.what_happened (derived from body when not stored)",
    ),
    "what_happened_paragraphs": _field(
        label="what_happened paragraphs",
        meaning="how many paragraphs the middle section is broken into",
        default=(3, 5),
        hard=(1, 10),
        prompt='the "what_happened" paragraph count',
        rubric=(
            "the golden rubric does not count paragraphs, so this is a prompt instruction only — and"
            " the 2-4 sentences per paragraph clause stays in the prompt, unowned"
        ),
        measured="blank-line-separated blocks in what_happened (derived from body when not stored)",
    ),
    "why_it_matters_words": _field(
        label="why_it_matters length",
        meaning="the word budget for the consequence paragraph",
        default=(70, 120),
        hard=(20, 400),
        prompt='the "why_it_matters" budget',
        rubric="evaluation flags why_it_matters_words_warn/fail (25 words of warning pad)",
        measured="words in content_versions.why_it_matters",
    ),
    "key_points": _field(
        label="key points",
        meaning="how many one-line takeaways a brief carries",
        default=(3, 5),
        hard=(1, 10),
        prompt='the "key_points" budget',
        rubric="evaluation flags too_few_key_points / too_many_key_points against this range",
        measured="length of content_versions.key_points_json",
    ),
    "caveats": _field(
        label="caveats",
        meaning="how many short uncertainty strings a brief may carry",
        default=(1, 4),
        hard=(0, 10),
        prompt='the "caveats" budget',
        rubric=(
            "evaluation only asks whether caveats exist at all (missing_caveats), so this ceiling is"
            " a prompt instruction rather than a scored limit"
        ),
        measured="length of content_versions.caveats_json",
    ),
}

#: Printed with the profile, because "35-60" is not self-explanating about which of the three places
#: the number takes effect.
WHERE_THEY_APPEAR = (
    "An approved profile is read when a brief is written: the numbers below are what the model is"
    " asked for. It never rewrites a stored brief, and it does not move the golden set's own"
    " thresholds."
)


# ------------------------------------------------------------------------------ field vocabulary


def known() -> tuple[str, ...]:
    """Every field a profile may hold, derived and all, in print order."""
    return tuple(FIELDS) + (DERIVED_FIELD,)


def describe(field: str) -> dict[str, Any]:
    """A copy of one field's definition, so a caller cannot edit the constant by accident."""
    return dict(FIELDS[require_field(field)])


def require_field(field: str) -> str:
    name = str(field or "").strip()
    if name == DERIVED_FIELD:
        raise ProfileError(
            f"{DERIVED_FIELD} is derived from body_words ({ACCEPTABLE_PAD[0]:+d}/"
            f"{ACCEPTABLE_PAD[1]:+d}) and cannot be set; change body_words instead",
            kind="derived_field",
        )
    if name not in FIELDS:
        raise ProfileError(
            f"unknown profile field {field!r}; this build has {', '.join(FIELDS)}",
            kind="unknown_field",
        )
    return name


def defaults() -> dict[str, list[int]]:
    """The numbers :mod:`lexbrief.ai.prompts` renders when no profile is approved."""
    out = {name: list(spec["default"]) for name, spec in FIELDS.items()}
    out[DERIVED_FIELD] = acceptable(out["body_words"])
    return out


def acceptable(value: object) -> list[int]:
    """``acceptable_words`` for a body range — the repair band, derived and never owned.

    Takes the pair (``[300, 450]``) or a whole voice mapping and reads ``body_words`` out of it, so a
    caller holding either form gets one answer. A range of whole numbers with a pad is the only
    definition, which is what keeps the prompt's 300-450 and the generator's 280-550 from being two
    numbers somebody has to remember to change together.
    """
    pair = value.get("body_words") if isinstance(value, Mapping) else value
    items: list[int] = []
    for item in (pair or []):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ProfileError(f"a body range is two whole numbers, got {value!r}", kind="bad_value")
        items.append(int(item))
    if len(items) != 2 or any(item <= 0 for item in items):
        raise ProfileError(f"a body range is two positive whole numbers, got {value!r}", kind="bad_value")
    return [items[0] + ACCEPTABLE_PAD[0], items[1] + ACCEPTABLE_PAD[1]]


def normalise(field: str, value: object) -> list[int]:
    """The pair this field accepts, or a refusal that prints the span it wanted.

    A one-element list is read as "both ends" (a target with no range), which is how a proposal for
    ``lead_sentences [2, 2]`` reaches the code as ``[2]`` without anyone writing the same number
    twice. Floats are refused rather than rounded: a profile holding 35.7 words means the caller
    divided something it should not have.
    """
    name = require_field(field)
    spec = FIELDS[name]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not float(value).is_integer():
            raise ProfileError(
                f"{name} holds whole words, got {value!r}", kind="bad_value"
            )
        items = [int(value)]
    elif isinstance(value, (list, tuple)):
        items = list(value)
        if not items or len(items) > 2:
            raise ProfileError(
                f"{name} takes one number or a [low, high] pair, got {value!r}", kind="bad_value"
            )
        if any(
            not isinstance(item, (int, float)) or isinstance(item, bool) for item in items
        ):
            raise ProfileError(f"{name} holds whole numbers, got {value!r}", kind="bad_value")
        if any(
            isinstance(item, float) and not float(item).is_integer() for item in items
        ):
            raise ProfileError(f"{name} holds whole numbers, got {value!r}", kind="bad_value")
        items = [int(item) for item in items]
    else:
        raise ProfileError(
            f"{name} takes a number or a [low, high] pair, got {value!r}", kind="bad_value"
        )
    if len(items) == 1:
        items = [items[0], items[0]]
    low, high = items
    floor, ceiling = spec["hard"]
    if low > high:
        raise ProfileError(
            f"{name} would read {low}-{high}, which asks for a low above its own high",
            kind="bad_value",
        )
    if low < floor or high > ceiling:
        raise ProfileError(
            f"{name} must stay inside {floor}-{ceiling} ({spec['label']}), got {low}-{high}",
            kind="out_of_span",
        )
    return [low, high]


def clean(changes: Mapping[str, Any] | Iterable[tuple[str, Any]] | None) -> dict[str, list[int]]:
    """A validated field→pair mapping, with ``acceptable_words`` derived from ``body_words``.

    Unknown keys raise rather than being ignored: a caller that means ``lead_word_count`` and writes
    it gets silence today and a profile that never changed, which is the worst possible outcome for a
    feature whose whole job is to record what the owner wanted.
    """
    items = dict(changes or {})
    out: dict[str, list[int]] = {}
    for field, value in items.items():
        out[require_field(str(field))] = normalise(str(field), value)
    if "body_words" in out:
        out[DERIVED_FIELD] = acceptable(out["body_words"])
    return out


# ------------------------------------------------------------------------------------ the owner


def require_actor(actor: object, *, action: str) -> str:
    """The name behind a write, refusing the ones that belong to automation.

    ``action`` is printed, not used: the refusal has to say who may do the thing, and a message that
    only says "not allowed" gets read as a bug rather than as a rule.
    """
    name = str(actor or "").strip()
    if name.lower() in AUTOMATION_ACTORS:
        raise ProfileError(
            f"{action or 'change'} the house style needs the owner's name: {name or 'nobody'} is a"
            f" program, and {' '.join(sorted(a for a in AUTOMATION_ACTORS if a))} are the names"
            " automation is allowed to write under (a proposal, never an approval)",
            kind="not_the_owner",
        )
    if len(name) > 60:
        raise ProfileError(
            f"an actor name longer than 60 characters ({name[:20]}…) is not a name", kind="bad_actor"
        )
    return name


# ----------------------------------------------------------------------------------------- reads


def _table(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'editorial_profiles' LIMIT 1"
        ).fetchone()
        is not None
    )


def row(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> dict[str, Any]:
    """The stored profile row, or ``{}`` when this machine has none."""
    if not _table(conn):
        return {}
    found = conn.execute(
        "SELECT profile_id, name, voice_json, status, created_at, updated_at, approved_at"
        " FROM editorial_profiles WHERE name = ?",
        (str(name or DEFAULT_PROFILE),),
    ).fetchone()
    return dict(found) if found else {}


def stored(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> dict[str, Any]:
    """What is actually in ``voice_json``, with the parts of it this build cannot honour listed.

    A key the registry does not know is reported, not dropped. An owner may have typed
    ``reading_level`` into the JSON by hand; quietly rebuilding the row without it would make the
    profile read as though the request was never made.
    """
    raw = row(conn, name=name)
    fields: dict[str, list[int]] = {}
    unknown: list[str] = []
    invalid: list[dict[str, str]] = []
    if raw:
        try:
            payload = json.loads(str(raw.get("voice_json") or "{}"))
        except json.JSONDecodeError as exc:
            raise ProfileError(
                f"profile {raw.get('name')} holds JSON this build cannot read: {exc}",
                kind="bad_json",
            ) from exc
        if not isinstance(payload, dict):
            raise ProfileError(
                f"profile {raw.get('name')} voice_json is a"
                f" {type(payload).__name__}, not an object of field: [low, high]",
                kind="bad_json",
            )
        for field, value in payload.items():
            key = str(field)
            if key == DERIVED_FIELD:
                continue  # recomputed on every read, so a stored copy is never trusted
            if key not in FIELDS:
                unknown.append(key)
                continue
            try:
                fields[key] = normalise(key, value)
            except ProfileError as exc:
                invalid.append({"field": key, "value": repr(value), "why": str(exc)})
    return {
        "name": str(name or DEFAULT_PROFILE),
        "present": bool(raw),
        "profile_id": str(raw.get("profile_id") or ""),
        "status": str(raw.get("status") or ""),
        "created_at": str(raw.get("created_at") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
        "approved_at": str(raw.get("approved_at") or ""),
        "fields": fields,
        "unknown": sorted(unknown),
        "invalid": invalid,
    }


def voice(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> dict[str, Any]:
    """The numbers a brief would be written to right now, and where they came from.

    A ``proposed`` profile changes nothing: its fields are reported under ``proposed`` and the live
    numbers stay the prompt's defaults. That is the difference between a suggestion someone typed and
    a house style the generator uses, and it is visible here rather than only in a status column.
    """
    held = stored(conn, name=name)
    merged = defaults()
    live: dict[str, list[int]] = {}
    if held["present"] and held["status"] == "approved":
        live = dict(held["fields"])
    merged.update(live)
    if "body_words" in live:
        merged[DERIVED_FIELD] = acceptable(live["body_words"])
    changed = sorted(field for field in live if merged[field] != defaults()[field])
    return {
        "name": held["name"],
        "profile_id": held["profile_id"],
        "present": held["present"],
        "status": held["status"] or "no profile",
        "approved": bool(live),
        "approved_at": held["approved_at"],
        "updated_at": held["updated_at"],
        "fields": merged,
        "live": live,
        "changed": changed,
        "unknown": held["unknown"],
        "invalid": held["invalid"],
        "source": (
            f"approved profile {held['name']} ({held['profile_id']})"
            if live
            else "the prompt's own numbers — no approved profile exists on this machine"
        ),
    }


def is_default(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> bool:
    """Whether a brief written now would be asked for exactly what the prompt hardcodes."""
    return not voice(conn, name=name)["changed"]


def prompt_suffix(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> str:
    """The tag that records which voice a stored brief was written under.

    Empty while nothing is approved, so ``prompt_version`` stays the string every existing row and
    report already prints. Once a profile is live the name travels with the brief, because a length
    flag two months later is only interpretable against the numbers the writer was given.
    """
    data = voice(conn, name=name)
    if not data["changed"]:
        return ""
    return f"+voice:{data['name']}"


def repair_band(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> tuple[int, int]:
    """``(min, max)`` the generator compares a draft against before it asks for a repair."""
    pair = voice(conn, name=name)["fields"][DERIVED_FIELD]
    return (int(pair[0]), int(pair[1]))


# ---------------------------------------------------------------------------------------- writes


def ensure(
    conn: sqlite3.Connection,
    *,
    name: str = DEFAULT_PROFILE,
    actor: str,
    reason: str = "",
    status: str = "proposed",
) -> dict[str, Any]:
    """Create the profile row if it is missing, in the state ``actor`` is allowed to create it in.

    ``ensure`` never approves: an owner who wants the numbers live calls :func:`set_fields`, which is
    the path that writes ``approved`` and stamps ``approved_at``. A row created here holds no fields,
    so the live numbers are still the prompt's own until a proposal is accepted.
    """
    if status not in STATUSES:
        raise ProfileError(
            f"a profile is {' or '.join(STATUSES)}, not {status!r}", kind="bad_status"
        )
    who = require_actor(actor, action="create")
    existing = row(conn, name=name)
    if existing:
        return {"profile_id": existing["profile_id"], "created": False, "row": existing}
    from lexbrief.storage.migrations import deterministic_id

    profile_id = deterministic_id("prf", str(name))
    moment = utc_now()
    conn.execute(
        "INSERT INTO editorial_profiles (profile_id, name, voice_json, status, created_at,"
        " updated_at, approved_at) VALUES (?, ?, '{}', ?, ?, ?, ?)",
        (profile_id, str(name), status, moment, moment, moment if status == "approved" else ""),
    )
    conn.commit()
    return {
        "profile_id": profile_id,
        "created": True,
        "status": status,
        "actor": who,
        "reason": str(reason or ""),
        "row": row(conn, name=name),
    }


def set_fields(
    conn: sqlite3.Connection,
    changes: Mapping[str, Any] | None,
    *,
    actor: str,
    name: str = DEFAULT_PROFILE,
    reason: str = "",
    batch: str = "",
) -> dict[str, Any]:
    """Make ``changes`` the house style. The only path in this module that writes ``approved``.

    The row is written whole, so a stored copy is always internally consistent, and the return value
    carries the before and after of every field touched. Nothing outside ``editorial_profiles`` is
    modified: no content row, no version, no export, and no provider ledger row.
    """
    who = require_actor(actor, action="approve")
    wanted = clean(changes)
    if not wanted:
        raise ProfileError(
            "no fields to change; name at least one of " + ", ".join(FIELDS), kind="nothing_to_do"
        )
    held = stored(conn, name=name)
    before = voice(conn, name=name)["fields"]
    moment = utc_now()
    from lexbrief.storage.migrations import deterministic_id

    profile_id = held["profile_id"] or deterministic_id("prf", str(name))
    merged = dict(held["fields"])
    merged.update(wanted)
    merged.pop(DERIVED_FIELD, None)
    payload = json.dumps(merged, ensure_ascii=False, sort_keys=True)
    if held["present"]:
        conn.execute(
            "UPDATE editorial_profiles SET voice_json = ?, status = 'approved', updated_at = ?,"
            " approved_at = ? WHERE profile_id = ?",
            (payload, moment, held["approved_at"] or moment, profile_id),
        )
    else:
        conn.execute(
            "INSERT INTO editorial_profiles (profile_id, name, voice_json, status, created_at,"
            " updated_at, approved_at) VALUES (?, ?, ?, 'approved', ?, ?, ?)",
            (profile_id, str(name), payload, moment, moment, moment),
        )
    conn.commit()
    after = voice(conn, name=name)["fields"]
    return {
        "profile_id": profile_id,
        "name": str(name),
        "actor": who,
        "reason": str(reason or ""),
        "batch": str(batch or ""),
        "before": {field: list(before[field]) for field in wanted},
        "after": {field: list(after[field]) for field in wanted},
        "changed": sorted(field for field in wanted if before[field] != after[field]),
        "written_at": moment,
        "stored": after,
    }


def restore(
    conn: sqlite3.Connection,
    field: str,
    value: object,
    *,
    actor: str,
    name: str = DEFAULT_PROFILE,
    reason: str = "",
    batch: str = "",
) -> dict[str, Any]:
    """Put one field back to a value that is already known, which is what a reversal is.

    The caller passes the value that was stored before the change — :mod:`lexbrief.analytics.learning`
    reads it out of ``profile_proposals.from_value`` rather than recomputing it, so a reversal still
    puts back what the profile said even if the registry's defaults have since been edited.
    """
    key = require_field(field)
    return set_fields(
        conn,
        {key: value},
        actor=actor,
        name=name,
        reason=reason,
        batch=batch,
    )


def reset_to_prompt_defaults(
    conn: sqlite3.Connection,
    *,
    actor: str,
    name: str = DEFAULT_PROFILE,
    reason: str = "",
) -> dict[str, Any]:
    """Empty the stored voice so every number comes back from the prompt's own literals.

    This is the honest form of "undo everything": the profile row stays (with its history) and stops
    overriding. Deleting the row would take the audit trail with it.
    """
    who = require_actor(actor, action="reset")
    held = stored(conn, name=name)
    if not held["present"]:
        return {"profile_id": "", "cleared": [], "note": "no profile row exists, so nothing to clear"}
    before = dict(held["fields"])
    moment = utc_now()
    conn.execute(
        "UPDATE editorial_profiles SET voice_json = '{}', status = 'proposed', updated_at = ?"
        " WHERE profile_id = ?",
        (moment, held["profile_id"]),
    )
    conn.commit()
    return {
        "profile_id": held["profile_id"],
        "name": str(name),
        "actor": who,
        "cleared": sorted(before),
        "reason": str(reason or ""),
        "written_at": moment,
    }


# ------------------------------------------------------------------------------- for the report


def history(
    conn: sqlite3.Connection,
    *,
    profile_id: str = "",
    name: str = DEFAULT_PROFILE,
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Every proposal ever made about this profile, newest first, whatever happened to it.

    Reads ``profile_proposals`` directly rather than asking
    :mod:`lexbrief.analytics.learning` for it, because the store has to be readable on a machine
    where the learning agent has never run, and a profile with no proposal history is the normal
    state, not an error one.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'profile_proposals' LIMIT 1"
    ).fetchone():
        return []
    wanted = profile_id or str(row(conn, name=name).get("profile_id") or "")
    if not wanted:
        return []
    sql = "SELECT * FROM profile_proposals WHERE profile_id = ? ORDER BY created_at DESC, field"
    args: list[Any] = [wanted]
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    out: list[dict[str, Any]] = []
    for found in conn.execute(sql, args).fetchall():
        entry = dict(found)
        entry["evidence"] = _loads(entry.get("evidence_json"), [])
        entry["applied"] = _loads(entry.get("applied_json"), {})
        entry["detail"] = _loads(entry.get("detail_json"), {})
        out.append(entry)
    return out


def _loads(raw: object, fallback: Any) -> Any:
    try:
        return json.loads(str(raw or "")) if raw else fallback
    except json.JSONDecodeError:
        return fallback


def watch_out(conn: sqlite3.Connection, changes: Mapping[str, Any] | None) -> list[str]:
    """What else moves when these fields do — the side effects a diff cannot hide.

    Three real ones: the repair band follows ``body_words``; two of the golden set's numbers are
    hardcoded in the evaluator and will not follow at all; and the golden set's thresholds are its
    own file, deliberately untouched, so a widened profile shows up as new flags until the owner
    raises the yardstick on purpose.
    """
    wanted = clean(changes)
    out: list[str] = []
    if "body_words" in wanted:
        band = wanted[DERIVED_FIELD]
        out.append(
            f"acceptable_words moves with it to {band[0]}-{band[1]}, which is what the generator"
            " compares a draft against before spending a second model call on a length repair"
        )
    # ``clean`` adds the derived repair band, and this loop walks the registry's rubric notes: the band
    # has already spoken above, and it has no FIELDS entry to look a rubric up in.
    for field in sorted(name for name in wanted if name in FIELDS):
        rubric = FIELDS[field]["rubric"]
        if "hardcodes" in rubric:
            out.append(f"{field}: {rubric}")
    if out or wanted:
        out.append(
            "the golden set keeps its own thresholds, so an approved change is measurable against"
            " the old rubric — which is the point of having one"
        )
    return out


def explain(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> list[str]:
    """The profile as the owner reads it: live numbers, their source, and what is only proposed."""
    data = voice(conn, name=name)
    lines = [
        f"Editorial profile {data['name']}"
        + (f" ({data['profile_id']})" if data["profile_id"] else " (no row stored yet)"),
        f"  live numbers come from: {data['source']}",
    ]
    if data["changed"]:
        lines.append(
            f"  approved by the owner, differing from the prompt in {len(data['changed'])} field(s):"
            f" {', '.join(data['changed'])}"
        )
    lines.append("")
    lines.append(f"  {'field':<22} {'now':>10}   {'prompt default':>14}   what it controls")
    for field, spec in FIELDS.items():
        now = data["fields"][field]
        base = defaults()[field]
        mark = "→" if now != base else " "
        lines.append(
            f"  {field:<22} {now[0]:>4}-{now[1]:<5} {base[0]:>7}-{base[1]:<6} {mark} {spec['label']}"
            f" — {spec['meaning']}"
        )
    derived = data["fields"][DERIVED_FIELD]
    lines.append(
        f"  {DERIVED_FIELD:<22} {derived[0]:>4}-{derived[1]:<5} {'derived':>14}    the repair band"
        f" (body_words {ACCEPTABLE_PAD[0]:+d}/{ACCEPTABLE_PAD[1]:+d})"
    )
    if data["unknown"]:
        lines.append(
            f"  ignored: voice_json holds {', '.join(data['unknown'])}, which this build has no"
            " prompt line for — stored, not honoured, not deleted"
        )
    for item in data["invalid"]:
        lines.append(f"  refused: {item['field']} — {item['why']}")
    lines.append("")
    lines.append(f"  {WHERE_THEY_APPEAR}")
    return lines


def golden_fragment(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> str:
    """The ``thresholds`` block for ``data/golden/*.json`` matching this profile.

    Printed on request and never written: the golden file is the owner's fixed yardstick, and a
    scorer that reads its thresholds from the same row it is judging would tell the owner that the
    style they just changed was always fine.
    """
    fields = voice(conn, name=name)["fields"]
    payload = {
        field: [int(fields[field][0]), int(fields[field][1])]
        for field in ("body_words", "acceptable_words", "lead_words", "what_happened_words",
                      "why_it_matters_words", "headline_words", "key_points")
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def summary(conn: sqlite3.Connection, *, name: str = DEFAULT_PROFILE) -> dict[str, Any]:
    """The shape of this profile for a dashboard: state, live field count, and the open proposals."""
    data = voice(conn, name=name)
    open_rows = [entry for entry in history(conn, name=name) if entry.get("status") == "proposed"]
    return {
        "name": data["name"],
        "profile_id": data["profile_id"],
        "present": data["present"],
        "status": data["status"],
        "approved": data["approved"],
        "approved_at": data["approved_at"],
        "live_fields": len(data["live"]),
        "changed": data["changed"],
        "unknown_fields": data["unknown"],
        "invalid_fields": [item["field"] for item in data["invalid"]],
        "open_proposals": len(open_rows),
        "history_rows": len(history(conn, name=name)),
        "source": data["source"],
        "fields": data["fields"],
    }


# ------------------------------------------------------------------------------- registry guards


def check_registry(*, rubric_defaults: Mapping[str, Any] | None = None) -> list[str]:
    """Every way this module could contradict the prompt or the rubric, checked as one list.

    Called by a test rather than at import time, because a broken registry must not be able to stop
    the pipeline; a test that names the drift is the right place for it. Checks that each default is
    inside its own span, that the derived band still equals the numbers ``lexbrief.ai.generator``
    compares against, and that every field the golden rubric reads exists here under the same name
    with the same pair.
    """
    problems: list[str] = []
    for field, spec in FIELDS.items():
        low, high = spec["default"]
        floor, ceiling = spec["hard"]
        if not floor <= low <= high <= ceiling:
            problems.append(
                f"{field}: default {low}-{high} is not inside its own span {floor}-{ceiling}"
            )
    base = defaults()
    if base[DERIVED_FIELD] != [280, 550]:
        problems.append(
            f"{DERIVED_FIELD} derives to {base[DERIVED_FIELD]}, not the [280, 550] the generator"
            " and the rubric both use today"
        )
    for key, value in (rubric_defaults or {}).items():
        if key == DERIVED_FIELD or key not in FIELDS:
            continue
        if list(value) != FIELDS[key]["default"]:
            problems.append(
                f"the golden rubric reads {key} as {list(value)} while the profile default is"
                f" {FIELDS[key]['default']}"
            )
    return problems
