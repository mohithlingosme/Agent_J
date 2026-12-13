"""The owner's controls: one master pause, and an opt-in per platform that defaults to off.

Two rules from the brief are load-bearing here, and they are the reason this is a module
rather than a few ``if`` statements scattered through the adapters:

* **"The owner must always have a master pause control."** So the pause lives in the database,
  is read by the one function every outbound call goes through, and cannot be skipped by a
  caller that forgot to ask. When it is on, *nothing leaves this machine* — not an automatic
  run, not a manual press. What still works is everything local: exporting, packaging, drawing,
  cutting, verifying. A pause that only stopped the scheduler would be a pause an adapter could
  walk past.
* **"Automatic publishing is only ever an explicit per-platform opt-in the owner turns on."**
  ``publish_controls.automatic`` defaults to 0 for every platform, and turning it on takes a
  written confirmation in the same call, so a mistyped flag cannot put the owner's site on a
  timer. Approval stays the default path: a piece is published because a person said so.

The two are independent on purpose. ``paused`` says "stop now, everything"; ``automatic`` says
"this channel may act without me pressing a button". A paused platform with opt-in still on
resumes exactly where it was, which is what an owner pausing over the weekend expects.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from lexbrief.distribute.store import (
    PLATFORMS,
    DistributionError,
    require_platform,
)
from lexbrief.storage.repo import utc_now

#: The row that holds the master pause. Not a platform, so it is excluded wherever the
#: per-platform rows are enumerated.
MASTER = "*"

#: What the panel and the CLI print for a paused install, verbatim, so a red banner and a
#: terminal line cannot describe the same state in two different ways.
PAUSE_MESSAGE = (
    "the master pause is on: nothing leaves this machine, and no platform was contacted. "
    "Local work still runs. Resume with `scripts\\distribute.cmd resume --reason \"...\"`."
)


def _row(conn: sqlite3.Connection, platform: str) -> dict[str, Any] | None:
    found = conn.execute(
        "SELECT * FROM publish_controls WHERE platform = ?", (platform,)
    ).fetchone()
    return dict(found) if found is not None else None


#: What a platform with no row means. These are also the values :func:`_ensure` inserts, which is
#: the whole reason a read can answer a question about a row that does not exist yet: seeding
#: defaults and having them are the same state, so :func:`_view` needs no write to be truthful.
DEFAULT_ROW: dict[str, Any] = {
    "paused": 0,
    "automatic": 0,
    "reason": "",
    "actor": "system",
    "changed_at": "",
}


def _ensure(conn: sqlite3.Connection, platform: str, *, at: str = "") -> dict[str, Any]:
    """Create the control row for a platform if nobody has touched it yet.

    The defaults are the safe way round and they are also what the absence of a row means, so a
    fresh database behaves exactly like an initialised one. Callers that are about to *write* the
    row use this; callers that only want to know should use :func:`_view`, which is why the panel's
    read path stopped growing a table (#122).
    """
    row = _row(conn, platform)
    if row is not None:
        return row
    stamp = at or utc_now()
    conn.execute(
        """
        INSERT INTO publish_controls (platform, paused, automatic, reason, actor, changed_at)
        VALUES (?, 0, 0, '', 'system', ?)
        """,
        (platform, stamp),
    )
    conn.commit()
    return _row(conn, platform) or {"platform": platform, **DEFAULT_ROW, "changed_at": stamp}


def _view(conn: sqlite3.Connection, platform: str) -> dict[str, Any]:
    """The control row for ``platform``, or its defaults when there is none. Writes nothing."""
    return _row(conn, platform) or {"platform": platform, **DEFAULT_ROW}


def initialize(conn: sqlite3.Connection, *, at: str = "") -> dict[str, Any]:
    """Make sure every platform and the master row exist. Idempotent, writes nothing else.

    Nothing on a read path needs this any more -- :func:`state` describes absent rows correctly --
    so it exists for an owner or a script that wants the table populated before it starts diffing
    it against itself.
    """
    stamp = at or utc_now()
    created = [platform for platform in (MASTER, *PLATFORMS) if _row(conn, platform) is None]
    for platform in (MASTER, *PLATFORMS):
        _ensure(conn, platform, at=stamp)
    return {"created": created, "already_present": len(PLATFORMS) + 1 - len(created)}


def state(conn: sqlite3.Connection) -> dict[str, Any]:
    """Everything the controls know, in one structure. Reads nothing else and writes nothing.

    That promise is the reason this function reads rows through :func:`_view` rather than
    :func:`_ensure`: the panel header, the morning screen and every studio page ask this question,
    and seeding the default rows from inside it meant the first page load of a fresh database
    committed six INSERTs -- a read path that writes is also a read path that cannot be proved
    read-only, which is what the studio's table-count test is for (#122).

    ``paused`` is the master pause; ``platforms[name].blocked`` is the answer to "could this
    channel send right now", which is the pause *or* the channel's own hold. Callers that want
    one decision should use :func:`check`, not read this and reconstruct the rule.
    """
    master = _view(conn, MASTER)
    master_paused = bool(int(master.get("paused") or 0))
    platforms: dict[str, dict[str, Any]] = {}
    for name in PLATFORMS:
        row = _view(conn, name)
        paused = bool(int(row.get("paused") or 0))
        platforms[name] = {
            "platform": name,
            "paused": paused,
            "automatic": bool(int(row.get("automatic") or 0)),
            "blocked": master_paused or paused,
            "reason": str(row.get("reason") or ""),
            "actor": str(row.get("actor") or ""),
            "changed_at": str(row.get("changed_at") or ""),
        }
    held = [name for name, values in platforms.items() if values["blocked"]]
    loose = [name for name, values in platforms.items() if values["automatic"]]
    return {
        "paused": master_paused,
        "reason": str(master.get("reason") or ""),
        "actor": str(master.get("actor") or ""),
        "changed_at": str(master.get("changed_at") or ""),
        "platforms": platforms,
        "blocked_platforms": held,
        "automatic_platforms": loose,
        "summary": (
            PAUSE_MESSAGE
            if master_paused
            else (
                "no pause: every channel may send when asked"
                if not held
                else f"no master pause; held per platform: {', '.join(held)}"
            )
        ),
        "automatic_note": (
            "no channel is opted in to automatic publishing — every send is an owner action"
            if not loose
            else "automatic publishing is on for: " + ", ".join(loose)
        ),
    }


def is_paused(conn: sqlite3.Connection, platform: str = "") -> bool:
    """Whether anything outbound is stopped, optionally for one channel only."""
    values = state(conn)
    if not platform:
        return bool(values["paused"])
    return bool(values["platforms"][require_platform(platform)]["blocked"])


def check(conn: sqlite3.Connection, platform: str) -> dict[str, Any]:
    """The single decision every outbound path asks for. Never raises; reports."""
    name = require_platform(platform)
    values = state(conn)
    entry = values["platforms"][name]
    if values["paused"]:
        return {
            "allowed": False,
            "kind": "paused",
            "platform": name,
            "why": PAUSE_MESSAGE,
            "automatic": entry["automatic"],
        }
    if entry["paused"]:
        return {
            "allowed": False,
            "kind": "paused",
            "platform": name,
            "why": (
                f"{name} is held on its own: {entry['reason'] or 'no reason was given'}"
                ". Lift it with "
                f"`scripts\\distribute.cmd resume --platform {name}`."
            ),
            "automatic": entry["automatic"],
        }
    return {
        "allowed": True,
        "kind": "clear",
        "platform": name,
        "why": "",
        "automatic": entry["automatic"],
    }


def gate(conn: sqlite3.Connection, platform: str) -> dict[str, Any]:
    """:func:`check`, raising when the answer is no.

    Adapters call this *before* building a request, so a paused system does the work of refusing
    rather than the work of preparing to send and then throwing away the network call.
    """
    answer = check(conn, platform)
    if not answer["allowed"]:
        raise DistributionError(answer["why"], kind=answer["kind"])
    return answer


def pause(
    conn: sqlite3.Connection,
    *,
    actor: str,
    reason: str = "",
    platform: str = MASTER,
    at: str = "",
) -> dict[str, Any]:
    """Stop a channel, or everything. Refuses to record a pause with no owner behind it."""
    name = MASTER if not platform else str(platform).strip().lower()
    if name != MASTER:
        name = require_platform(name)
    speaker = str(actor or "").strip()
    if not speaker:
        raise DistributionError(
            "a pause needs an actor: this row is what tells you who stopped publishing",
            kind="missing_actor",
        )
    stamp = at or utc_now()
    _ensure(conn, MASTER)
    _ensure(conn, name)
    conn.execute(
        "UPDATE publish_controls SET paused = 1, reason = ?, actor = ?, changed_at = ?"
        " WHERE platform = ?",
        (str(reason or "")[:400], speaker[:60], stamp, name),
    )
    conn.commit()
    return state(conn)


def resume(
    conn: sqlite3.Connection,
    *,
    actor: str,
    reason: str = "",
    platform: str = MASTER,
    at: str = "",
) -> dict[str, Any]:
    """Lift a pause. ``automatic`` is left exactly as it was — see the module docstring."""
    name = MASTER if not platform else str(platform).strip().lower()
    if name != MASTER:
        name = require_platform(name)
    speaker = str(actor or "").strip()
    if not speaker:
        raise DistributionError(
            "resuming needs an actor, so the audit trail says who let traffic through",
            kind="missing_actor",
        )
    stamp = at or utc_now()
    _ensure(conn, MASTER)
    _ensure(conn, name)
    conn.execute(
        "UPDATE publish_controls SET paused = 0, reason = ?, actor = ?, changed_at = ?"
        " WHERE platform = ?",
        (str(reason or "")[:400], speaker[:60], stamp, name),
    )
    conn.commit()
    return state(conn)


def set_automatic(
    conn: sqlite3.Connection,
    platform: str,
    *,
    enabled: bool,
    actor: str,
    confirm: bool = False,
    reason: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Turn unattended publishing for one channel on or off.

    Turning it **on** takes ``confirm=True`` from the caller and a written ``reason``. Both are
    deliberate: this is the one switch that lets the platform act without a person in the loop,
    and the brief's rule is that it must be an explicit opt-in rather than a side effect of some
    other command. Turning it off needs neither.
    """
    name = require_platform(platform)
    speaker = str(actor or "").strip()
    if not speaker:
        raise DistributionError(
            "changing a publish control needs an actor", kind="missing_actor"
        )
    if enabled:
        if not confirm:
            raise DistributionError(
                f"automatic publishing on {name} is an owner decision and needs confirmation:"
                " pass --i-understand (CLI) or confirm=True (code), with a --reason that says"
                " why. Nothing was changed.",
                kind="needs_confirmation",
            )
        if not str(reason or "").strip():
            raise DistributionError(
                f"giving {name} leave to publish unattended needs a written reason; the row is"
                " the audit trail. Nothing was changed.",
                kind="needs_reason",
            )
    stamp = at or utc_now()
    _ensure(conn, name)
    conn.execute(
        "UPDATE publish_controls SET automatic = ?, actor = ?, changed_at = ?,"
        " reason = ? WHERE platform = ?",
        (1 if enabled else 0, speaker[:60], stamp, str(reason or "")[:400], name),
    )
    conn.commit()
    return state(conn)


def wants_automatic(conn: sqlite3.Connection, platform: str) -> bool:
    """Whether a scheduled run may act on this channel by itself."""
    return bool(state(conn)["platforms"][require_platform(platform)]["automatic"])


def render_markdown(values: Mapping[str, Any]) -> list[str]:
    """The control panel's view of the same facts, in the order an owner reads them."""
    data = dict(values or {})
    lines: list[str] = []
    paused = bool(data.get("paused"))
    lines.append(f"master pause: {'ON' if paused else 'off'}")
    if paused:
        lines.append(f"  since: {str(data.get('changed_at') or 'unknown')[:19]}")
        lines.append(f"  by: {str(data.get('actor') or 'unknown')[:60]}")
        lines.append(f"  reason: {str(data.get('reason') or 'none given')[:400]}")
    lines.append(f"state: {str(data.get('summary') or '')[:600]}")
    lines.append(f"note: {str(data.get('automatic_note') or '')[:400]}")
    lines.append("")
    lines.append(
        f"{'platform':<10} {'held':<6} {'automatic':<10} {'changed':<20} by"
    )
    platforms = dict(data.get("platforms") or {})
    for name in PLATFORMS:
        entry = dict(platforms.get(name) or {})
        lines.append(
            f"{name:<10} "
            f"{'yes' if entry.get('paused') else ('master' if paused else 'no'):<6} "
            f"{'yes' if entry.get('automatic') else 'no':<10} "
            f"{str(entry.get('changed_at') or '')[:19]:<20} "
            f"{str(entry.get('actor') or '-')[:30]}"
        )
    return lines


def setup_steps(values: Mapping[str, Any]) -> list[str]:
    """What an owner does next, derived from the state rather than written beside it."""
    data = dict(values or {})
    steps: list[str] = []
    if data.get("paused"):
        steps.append(
            'Resume when ready: scripts\\distribute.cmd resume --reason "back to normal"'
        )
    if not data.get("automatic_platforms"):
        steps.append(
            "Every channel is manual, which is the default. To let one act unattended:"
            " scripts\\distribute.cmd auto --platform website --on"
            " --i-understand --reason \"...\""
        )
    # A channel held by the master pause does not need its own resume line — telling an owner to run
    # five per-platform commands when one master command is what stopped them is noise that hides the
    # answer. Only a channel held on its own row appears here.
    for name, values in dict(data.get("platforms") or {}).items():
        if dict(values or {}).get("paused"):
            steps.append(
                f"scripts\\distribute.cmd resume --platform {name} --reason \"...\""
            )
    return steps
