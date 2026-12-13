"""Where a published piece actually went, kept as a row rather than as a claim.

A publish is not one event. The same brief is a page on the site, a carousel on LinkedIn,
a reel on Instagram and a video on YouTube, each with its own state, its own platform id
and its own failure. ``publications`` holds one row per ``(platform, brief_id)`` so "did
the Instagram one go out?" has an answer in the database instead of in a log file nobody
re-reads.

Three rules the module is written to:

* **The id is derived, never minted.** :func:`publication_identity` hashes the natural key,
  so a retry after a refused upload updates the same row. A fresh row per attempt would hide
  the failure count, which is the one number that tells an owner a channel is broken.
* **A platform's own answer is the only source for ``url`` and ``external_id``.** Nothing here
  builds a URL from a pattern and stores it as though the platform had returned it.
* **``verified`` means measured.** A file was opened, or a page was read back. ``published``
  with ``verified = 0`` is the honest middle state: the platform accepted the upload, and
  nobody has confirmed the result since.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import utc_now

#: The channels this build can do something about. ``newsletter`` is deliberately absent:
#: beehiiv's free-tier API access is unverified (``docs/ZERO_COST_PROVIDER_PLAN.md`` §6), and
#: a platform with no code behind it has no business holding rows.
PLATFORMS: tuple[str, ...] = ("website", "youtube", "instagram", "linkedin", "rss")

#: The declared provider row each platform maps to in ``lexbrief/providers/catalogue.py``. An
#: adapter that is not declared there is not allowed to make a call.
PLATFORM_PROVIDERS: dict[str, str] = {
    "website": "website-deploy",
    "youtube": "youtube-upload",
    "instagram": "instagram-graph",
    "linkedin": "linkedin",
    "rss": "website-deploy",
}

#: What a row may say about a channel.
#:
#: ``planned`` — this build knows the piece is meant to go out and nothing has happened yet.
#: ``package_ready`` — the files for the owner's manual step exist and were measured.
#: ``held`` — an outbound step was reached and stopped by the master pause, not by a failure.
#: ``uploading`` — mid-flight; a row caught here after a crash is a real interrupted attempt.
#: ``published`` — the platform accepted it. Not the same as verified.
#: ``marked_posted`` — the owner says they posted it themselves, from a package.
#: ``deferred`` — refused *for now*: quota spent, a dependency missing, credentials absent.
#: ``failed`` — attempted and the platform, or this machine, said no.
#: ``cancelled`` — withdrawn on purpose; nothing more will happen on this row.
STATES: tuple[str, ...] = (
    "planned",
    "package_ready",
    "held",
    "uploading",
    "published",
    "marked_posted",
    "deferred",
    "failed",
    "cancelled",
)

#: States where the piece is out, whichever way it got there.
OUT_STATES: frozenset[str] = frozenset({"published", "marked_posted"})

#: States that mean "nothing left this machine, and that was deliberate".
HELD_STATES: frozenset[str] = frozenset({"held", "deferred", "cancelled"})

#: A row's ``state`` may only be moved by an action, and this is every action this build has.
#: Kept as a constant because the CLI prints it: an owner reading an error should see the same
#: list the code enforces, not a paraphrase of it in prose.
WRITABLE_STATES: frozenset[str] = frozenset(STATES)


class DistributionError(RuntimeError):
    """A distribution action that cannot be carried out as asked.

    ``kind`` separates "you asked for something unknown" from "the platform refused" from "the
    owner's controls stopped this", so a report can name the right one without matching on the
    message. ``paused`` in particular is not a failure: it is the master pause doing what it
    was built to do.
    """

    kind = "distribution_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


def publication_identity(platform: str, brief_id: str) -> str:
    """The one id for this piece on this channel, whatever the retry count says."""
    return deterministic_id("pub", platform, brief_id)


def require_platform(platform: str) -> str:
    name = str(platform or "").strip().lower()
    if name not in PLATFORMS:
        raise DistributionError(
            f"unknown platform {platform!r}; this build ships {', '.join(PLATFORMS)}",
            kind="unknown_platform",
        )
    return name


def require_state(state: str) -> str:
    name = str(state or "").strip().lower()
    if name not in WRITABLE_STATES:
        raise DistributionError(
            f"unknown publication state {state!r}; the stored states are "
            f"{', '.join(STATES)}",
            kind="unknown_state",
        )
    return name


def _text(value: object, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value if value is not None else {}, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


def _loads(text: object, fallback: Any) -> Any:
    try:
        payload = json.loads(str(text or ""))
    except (TypeError, ValueError):
        return fallback
    return payload


_COLUMNS = (
    "publication_id",
    "platform",
    "brief_id",
    "event_id",
    "item_id",
    "provider_id",
    "state",
    "url",
    "external_id",
    "package_path",
    "scheduled_at",
    "published_at",
    "attempts",
    "last_attempt_at",
    "verified",
    "verify_detail",
    "automatic",
    "cost_inr",
    "error",
    "detail_json",
    "created_at",
    "updated_at",
)


def get(
    conn: sqlite3.Connection, platform: str, brief_id: str
) -> dict[str, Any] | None:
    """The stored row for one piece on one channel, hydrated for display."""
    row = conn.execute(
        "SELECT * FROM publications WHERE publication_id = ?",
        (publication_identity(require_platform(platform), str(brief_id or "")),),
    ).fetchone()
    return _hydrate(dict(row)) if row is not None else None


def for_brief(conn: sqlite3.Connection, brief_id: str) -> list[dict[str, Any]]:
    """Every channel this brief was meant for, in platform order."""
    rows = conn.execute(
        "SELECT * FROM publications WHERE brief_id = ? ORDER BY platform",
        (str(brief_id or ""),),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def list_rows(
    conn: sqlite3.Connection,
    *,
    platform: str = "",
    state: str = "",
    out_only: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Newest-touched first, with the same filters the CLI exposes."""
    clauses: list[str] = []
    params: list[Any] = []
    if platform:
        clauses.append("platform = ?")
        params.append(require_platform(platform))
    if state:
        clauses.append("state = ?")
        params.append(require_state(state))
    if out_only:
        clauses.append(f"state IN ({','.join('?' for _ in OUT_STATES)})")
        params.extend(sorted(OUT_STATES))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    cap = max(1, int(limit)) if limit else 100000
    rows = conn.execute(
        f"SELECT * FROM publications {where} ORDER BY updated_at DESC LIMIT ?",
        (*params, cap),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def record(
    conn: sqlite3.Connection,
    *,
    platform: str,
    brief_id: str,
    state: str,
    event_id: str = "",
    item_id: str = "",
    provider_id: str = "",
    url: object = None,
    external_id: object = None,
    package_path: object = None,
    scheduled_at: str = "",
    published_at: str = "",
    error: object = None,
    verified: bool | None = None,
    verify_detail: object = None,
    automatic: bool | None = None,
    attempt: bool = False,
    detail: Mapping[str, Any] | None = None,
    at: str = "",
) -> dict[str, Any]:
    """Write one channel's row, keeping whatever the caller did not name.

    ``url=None`` means "leave what the platform already told us alone"; ``url=""`` means
    "clear it". That distinction is the whole reason for the sentinel: a retry that fails must
    not erase the live URL of a piece that is still published, and a withdrawal must not leave
    an old link behind looking current.

    ``attempt`` bumps the counter and stamps the time, and is only passed by a caller that
    actually reached for the network or the disk. Recording a decision is not an attempt.

    Returns the stored row plus ``created``, so a report can say whether this channel is new.
    """
    name = require_platform(platform)
    status = require_state(state)
    if not str(brief_id or "").strip():
        raise DistributionError(
            f"{name}: a publication row needs the brief it belongs to",
            kind="missing_brief",
        )
    stamp = at or utc_now()
    identity = publication_identity(name, str(brief_id))
    existing = conn.execute(
        "SELECT * FROM publications WHERE publication_id = ?", (identity,)
    ).fetchone()
    previous = dict(existing) if existing is not None else None

    merged: dict[str, Any] = {
        "publication_id": identity,
        "platform": name,
        "brief_id": _text(brief_id, 64),
        "event_id": _text(event_id if event_id else (previous or {}).get("event_id"), 64),
        "item_id": _text(item_id if item_id else (previous or {}).get("item_id"), 64),
        "provider_id": _text(
            provider_id if provider_id else (previous or {}).get("provider_id")
            or PLATFORM_PROVIDERS[name],
            64,
        ),
        "state": status,
        "url": _text(url, 500) if url is not None else _text((previous or {}).get("url"), 500),
        "external_id": (
            _text(external_id, 120)
            if external_id is not None
            else _text((previous or {}).get("external_id"), 120)
        ),
        "package_path": (
            _text(package_path, 500)
            if package_path is not None
            else _text((previous or {}).get("package_path"), 500)
        ),
        "scheduled_at": _text(scheduled_at if scheduled_at else (previous or {}).get("scheduled_at"), 40),
        "published_at": _text(
            published_at if published_at else (previous or {}).get("published_at"), 40
        ),
        "attempts": int((previous or {}).get("attempts") or 0) + (1 if attempt else 0),
        "last_attempt_at": stamp if attempt else _text((previous or {}).get("last_attempt_at"), 40),
        "verified": int(
            bool(verified)
            if verified is not None
            else int((previous or {}).get("verified") or 0)
        ),
        "verify_detail": _text(
            verify_detail if verify_detail is not None else (previous or {}).get("verify_detail"),
            400,
        ),
        "automatic": int(
            bool(automatic)
            if automatic is not None
            else int((previous or {}).get("automatic") or 0)
        ),
        "error": _text(error, 500) if error is not None else _text((previous or {}).get("error"), 500),
        "detail_json": _dumps(detail) if detail is not None else str(
            (previous or {}).get("detail_json") or "{}"
        ),
        # Both are write-once. A retry updates everything about the last attempt and nothing about
        # when the channel first existed, or what it cost — which the CHECK already forbids.
        "created_at": _text((previous or {}).get("created_at"), 40) or stamp,
        "cost_inr": 0,
        "updated_at": stamp,
    }

    if previous is None:
        placeholders = ", ".join("?" for _ in _COLUMNS)
        conn.execute(
            f"INSERT INTO publications ({', '.join(_COLUMNS)}) VALUES ({placeholders})",
            tuple(merged[column] for column in _COLUMNS),
        )
    else:
        assignments = ", ".join(
            f"{column} = ?" for column in _COLUMNS if column != "publication_id"
        )
        conn.execute(
            f"UPDATE publications SET {assignments} WHERE publication_id = ?",
            tuple(merged[column] for column in _COLUMNS if column != "publication_id")
            + (identity,),
        )
    conn.commit()
    row = get(conn, name, str(brief_id)) or merged
    return {"created": previous is None, "row": _hydrate(row)}


def remove_for_brief(conn: sqlite3.Connection, brief_id: str) -> list[str]:
    """Drop every channel row for a brief the owner deleted. Returns the platforms removed.

    Rejection is permanent in this platform — the brief row goes, its exports go, its packs go —
    so a publication row left behind would name a piece that no longer exists and count towards
    a total nobody can open.
    """
    rows = conn.execute(
        "SELECT platform FROM publications WHERE brief_id = ?", (str(brief_id or ""),)
    ).fetchall()
    if not rows:
        return []
    conn.execute("DELETE FROM publications WHERE brief_id = ?", (str(brief_id or ""),))
    conn.commit()
    return sorted({str(row[0]) for row in rows})


def history(conn: sqlite3.Connection, brief_id: str) -> list[dict[str, Any]]:
    """The stored detail of each channel's last run, for a panel or an audit."""
    entries: list[dict[str, Any]] = []
    for row in for_brief(conn, brief_id):
        detail = _loads(row.get("detail_json"), {})
        entries.append(
            {
                "platform": row.get("platform"),
                "state": row.get("state"),
                "attempts": int(row.get("attempts") or 0),
                "detail": detail if isinstance(detail, dict) else {},
            }
        )
    return entries


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Rows per state, plus per platform. Zero rows reads as an empty mapping."""
    states = {
        str(row[0]): int(row[1])
        for row in conn.execute(
            "SELECT state, COUNT(*) FROM publications GROUP BY state"
        ).fetchall()
    }
    platforms = {
        str(row[0]): int(row[1])
        for row in conn.execute(
            "SELECT platform, COUNT(*) FROM publications GROUP BY platform"
        ).fetchall()
    }
    total = int(
        conn.execute("SELECT COUNT(*) FROM publications").fetchone()[0] or 0
    )
    return {
        "total": total,
        "by_state": states,
        "by_platform": platforms,
        "out": sum(states.get(state, 0) for state in sorted(OUT_STATES)),
        "held": sum(states.get(state, 0) for state in sorted(HELD_STATES)),
        "failed": states.get("failed", 0),
        "verified": int(
            conn.execute(
                "SELECT COUNT(*) FROM publications WHERE verified = 1"
            ).fetchone()[0]
            or 0
        ),
    }


def monthly_outbound(conn: sqlite3.Connection, platform: str = "website") -> int:
    """How many times this channel has been used in the current UTC month.

    This is a count of what this build did, not a reading of the provider's meter — the only
    number Cloudflare or Google will give is their own, and neither is connected here. It exists
    so a documented free allowance can be compared against real local activity rather than a
    guess, and the report always labels it as ours.
    """
    if not platform:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM publications WHERE substr(published_at, 1, 7) = ?",
                (utc_now()[:7],),
            ).fetchone()[0]
            or 0
        )
    return int(
        conn.execute(
            """
            SELECT COUNT(*) FROM publications
             WHERE platform = ? AND substr(published_at, 1, 7) = ?
            """,
            (require_platform(platform), utc_now()[:7]),
        ).fetchone()[0]
        or 0
    )


def _hydrate(row: dict[str, Any]) -> dict[str, Any]:
    """Add the read-only views every renderer wants, so no caller re-derives them."""
    state = str(row.get("state") or "")
    row["verified_flag"] = bool(int(row.get("verified") or 0))
    row["automatic_flag"] = bool(int(row.get("automatic") or 0))
    row["is_out"] = state in OUT_STATES
    row["is_held"] = state in HELD_STATES
    row["state_meaning"] = STATE_MEANING.get(state, "")
    row["detail"] = _loads(row.get("detail_json"), {})
    return row


#: Shown verbatim wherever a state is printed. Same source as :data:`STATES`, so a panel and a
#: CLI cannot drift into describing the same row two different ways.
STATE_MEANING: dict[str, str] = {
    "planned": "meant to go out; nothing has been sent or built yet",
    "package_ready": "files are on disk for the owner's manual step",
    "held": "the master pause stopped this before it left the machine",
    "uploading": "an attempt is in progress",
    "published": "the platform accepted it; not yet checked by this build",
    "marked_posted": "the owner posted it by hand and said so",
    "deferred": "not now: credentials, quota or a missing dependency",
    "failed": "attempted, and the answer was no",
    "cancelled": "withdrawn on purpose; nothing further will happen",
}


def render_rows(rows: Sequence[Mapping[str, Any]], *, limit_width: int = 46) -> list[str]:
    """A compact table of publication rows for a terminal."""
    if not rows:
        return ["no publication rows"]
    lines = [
        f"{'platform':<10} {'state':<14} {'attempts':>8}  {'verified':<9}  piece",
    ]
    for row in rows:
        label = _text(row.get("url") or row.get("external_id") or row.get("brief_id"), limit_width)
        lines.append(
            f"{_text(row.get('platform'), 10):<10} {_text(row.get('state'), 14):<14} "
            f"{int(row.get('attempts') or 0):>8}  "
            f"{'yes' if int(row.get('verified') or 0) else 'no':<9}  {label}"
        )
    return lines
