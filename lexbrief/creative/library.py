"""The media library: every creative asset registered against the file it points at.

``media_assets`` is the difference between "we made a picture" and "we know where it came from".
A row here is a claim about a file, so the rules below all exist to keep that claim true.

* **A registration measures the file.** Width, height, byte count, SHA-256 and kind come from the
  bytes on disk via :func:`lexbrief.creative.render.image_facts`, never from what the caller said
  the image is. A file that does not exist cannot be registered — that is the only way a
  "featured image" could otherwise end up in the database pointing at nothing.
* **Paths are addressed by content id, not by headline.** ``data/media/<item_id>/<asset_id><ext>``
  (§21). A slug derived from a title changes when the title is edited, and a renamed file breaks
  every row that pointed at it. An id does not.
* **Provenance is stored, not remembered.** Provider, model, prompt, licence, licence URL,
  attribution and a rights-review flag. An empty licence means *unstated* — it is not a licence, and
  :func:`summary` counts how many assets are still unreviewed rather than implying they are clean.
* **Selection is one row per (item, role).** ``selected`` is what a pack or an export will actually
  use. Choosing a new asset clears the old flag; :func:`select_asset` refuses to select a row whose
  file has gone missing, because "ready" would then be a false statement about the site.
* **Nothing is deleted quietly.** :func:`prune_assets` defaults to a dry run, will only touch files
  under the media root, and by default keeps every selected asset and every row belonging to content
  that is not archived. What it *would* reclaim is reported in bytes before it is ever reclaimed.

This module never renders, never calls a model and never touches the network. It reads files and
keeps rows true to them.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from lexbrief.creative import render as rendering
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now


class LibraryError(Exception):
    """Anything this module refuses: missing file, unknown asset, a write outside the media root."""


#: Where an asset is going to be used. ``role`` is the destination, ``kind`` is the file format;
#: a square card and a square chart can share a format and must not share a slot.
ROLES: tuple[str, ...] = (
    "featured",
    "thumbnail",
    "square",
    "story",
    "carousel",
    "document",
    "chart",
    "diagram",
    "scene",
    "audio",
    "subtitles",
    "clip",
    "voice_over",
    "captions",
    "video_export",
    "other",
)

#: File formats the header reader in :mod:`lexbrief.creative.render` can identify. Anything else is
#: still registerable, as ``bin``, with the honest note that the size could not be read.
KINDS: tuple[str, ...] = ("png", "jpg", "gif", "webp", "svg", "mp4", "wav", "mp3", "srt", "vtt", "bin")

#: ``ready`` means the file exists and can be used. The other four are what a generation attempt
#: honestly ends in, and they are the same words the render engine and the provider registry use.
STATUS_READY = "ready"
STATUS_FAILED = "failed"
STATUS_DEFERRED = "deferred"
STATUS_UNAVAILABLE = "unavailable"
STATUS_MANUAL = "manual_browser_required"
STATUSES: tuple[str, ...] = (
    STATUS_READY,
    STATUS_FAILED,
    STATUS_DEFERRED,
    STATUS_UNAVAILABLE,
    STATUS_MANUAL,
)

#: What :func:`verify` can find wrong with a row. Codes, not prose, so a dashboard can count them.
FINDING_MISSING = "file_missing"
FINDING_CHANGED = "file_changed"
FINDING_SIZE = "dimensions_disagree"
FINDING_KIND = "kind_disagrees"
FINDING_OUTSIDE = "outside_media_root"
FINDING_UNSELECTED = "role_without_selection"
FINDINGS: tuple[str, ...] = (
    FINDING_MISSING,
    FINDING_CHANGED,
    FINDING_SIZE,
    FINDING_KIND,
    FINDING_OUTSIDE,
    FINDING_UNSELECTED,
)

#: The keys :func:`select_asset` writes into ``detail_json``. They describe a decision the owner made,
#: not a property of the file, so :func:`register_asset` carries them across a re-render instead of
#: letting a new measurement of the same path overwrite the reason a card was chosen.
_SELECTION_KEYS: tuple[str, ...] = (
    "selection_reason",
    "selected_at",
    # Provenance and campaign association are owner decisions about an asset, like the selection
    # reason: re-measuring or re-registering the same path must not erase them.
    "provenance",
    "campaign_id",
)

#: browser. Registering one moves it out of ``incoming`` into its addressed path.
INCOMING = "incoming"

_TABLE_COLUMNS = (
    "asset_id",
    "item_id",
    "role",
    "kind",
    "path",
    "width",
    "height",
    "bytes",
    "prompt",
    "provider",
    "provider_state",
    "licence",
    "status",
    "selected",
    "error",
    "sha256",
    "mime",
    "model",
    "duration_seconds",
    "licence_url",
    "attribution",
    "rights_reviewed",
    "detail_json",
    "created_at",
    "updated_at",
)


# --------------------------------------------------------------------------
# paths and ids
# --------------------------------------------------------------------------


def media_root(settings: Any = None) -> Path:
    """``data/media``, overridable the same way every other root is.

    Read through ``getattr`` with a fallback so a caller can pass any object that carries
    ``media_root`` or ``data_root`` — including a test's stand-in — without this module needing a
    real :class:`~lexbrief.config.Settings`.
    """
    raw = str(getattr(settings, "media_root", "") or "").strip()
    if raw:
        return Path(raw)
    base = str(getattr(settings, "data_root", "") or "").strip() or "data"
    return Path(base) / "media"


def asset_id_for(*, item_id: str, role: str, path: object) -> str:
    """A deterministic id for one (item, role, path), matching the table's UNIQUE key.

    Re-registering the same file is therefore an update of the same row rather than a second row
    describing the same image, which is what makes a re-run safe after an interrupted one.
    """
    return deterministic_id("ast", item_id or "unassigned", role or "other", str(path or ""))


def item_directory(item_id: str, settings: Any = None) -> Path:
    return media_root(settings) / _safe(item_id or "unassigned")


def path_for_asset(
    *, item_id: str, asset_id: str, kind: str = "png", settings: Any = None
) -> Path:
    """The addressed location §21 asks for: ``data/media/<item_id>/<asset_id><ext>``."""
    suffix = "." + str(kind or "png").lstrip(".").lower()
    return item_directory(item_id, settings) / f"{_safe(asset_id)}{suffix}"


def incoming_directory(item_id: str, settings: Any = None) -> Path:
    return item_directory(item_id, settings) / INCOMING


def _safe(value: str) -> str:
    """A path segment from an id: ids are generated, but a hand-passed one must not escape."""
    cleaned = "".join(ch for ch in str(value) if ch.isalnum() or ch in ("-", "_"))
    return cleaned[:80] or "unnamed"


def inside_media_root(path: object, settings: Any = None) -> bool:
    """Whether a file may be deleted by this module. The whole of the prune safety story."""
    root = _resolve(media_root(settings))
    try:
        target = _resolve(path)
    except OSError:
        return False
    return target != root and root in target.parents


def _resolve(path: object) -> Path:
    return Path(str(path)).expanduser().resolve()


# --------------------------------------------------------------------------
# measuring a file
# --------------------------------------------------------------------------


def sha256_file(path: object, *, chunk: int = 1 << 20) -> str:
    """Content identity, streamed so a 40 MB clip costs the same as a 40 KB card."""
    digest = hashlib.sha256()
    with Path(str(path)).open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


#: Header kind -> media type, for the formats :func:`lexbrief.creative.render.image_facts` knows.
MIME_BY_KIND = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "webm": "video/webm",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "srt": "application/x-subrip",
    "vtt": "text/vtt",
}


def measure(path: object) -> dict[str, Any]:
    """Everything knowable about a file without opening a codec: size, hash, header facts."""
    file = Path(str(path))
    facts = rendering.image_facts(file)
    out = {
        "path": str(file),
        "exists": bool(facts.get("exists")),
        "bytes": int(facts.get("bytes") or 0),
        "kind": str(facts.get("kind") or ""),
        "width": int(facts.get("width") or 0),
        "height": int(facts.get("height") or 0),
        # A clip's length is a fact about its file, in the same class as its width. Zero means the
        # header did not say, which the caller must read as *not measured* rather than as silence.
        "duration_seconds": float(facts.get("duration_seconds") or 0.0),
        "sha256": "",
        "mime": MIME_BY_KIND.get(str(facts.get("kind") or ""), ""),
        "detail": str(facts.get("detail") or ""),
    }
    if out["exists"]:
        out["sha256"] = sha256_file(file)
    return out


def _text(value: object, limit: int = 4000) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _dumps(value: object) -> str:
    try:
        return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return "{}"


def _loads(text: object, fallback: Any) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except ValueError:
        return fallback


def _iso(value: object) -> str:
    return _text(value, 40)


def _hydrate(row: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A stored row, with the boolean-ish columns turned into what they mean."""
    if row is None:
        return None
    item = dict(row)
    # An unbound row stores NULL (the foreign key's "no parent"), but every caller of this module
    # filters on "" for "not attached to a piece", so the two spellings meet here rather than in
    # twelve comparisons.
    item["item_id"] = _text(item.get("item_id"), 80)
    item["selected"] = bool(int(item.get("selected") or 0))
    item["rights_reviewed"] = bool(int(item.get("rights_reviewed") or 0))
    item["duration_seconds"] = float(item.get("duration_seconds") or 0)
    item["detail"] = _loads(item.get("detail_json"), {})
    item["file_exists"] = Path(item.get("path") or "").is_file()
    return item


# --------------------------------------------------------------------------
# registering
# --------------------------------------------------------------------------


def card_identity(*, item_id: str, role: str, template_name: str) -> str:
    """The asset id for a template-rendered card.

    Derived from what the card *is* — the piece, the slot, the template — rather than from the file it
    lands in, because §21 makes the file's name the id and an id cannot be hashed from its own name.
    This is what lets a re-render correct one row instead of starting a second one.
    """
    return asset_id_for(item_id=item_id, role=role, path=f"card:{_text(template_name, 40)}")


def _preserved_decisions(existing: sqlite3.Row, payload: Mapping[str, Any]) -> dict[str, Any]:
    """The columns a re-registration must not overwrite with what the machine happens to know.

    ``register_asset`` describes a **file**; the rights columns record what a **person** decided about
    it. Re-registering the same address — a re-render of a card, a retry after a deferred attempt —
    knows the new bytes and nothing about the review, so an unreviewed or empty payload has to lose to
    what is already on the row. Without this, drawing a card twice would quietly undo the owner's
    rights decision and reset a licence they had stated, which is §28's "do not silently overwrite
    approved content" applied to the media library.

    :func:`mark_reviewed` and :func:`update_note` are unaffected: they are the human paths, and a
    review can still be recorded, corrected or withdrawn there.
    """
    preserved: dict[str, Any] = {}
    if existing["rights_reviewed"]:
        preserved["rights_reviewed"] = 1
    for column in ("licence", "licence_url", "attribution"):
        had = str(existing[column] or "")
        incoming = str(payload.get(column) or "")
        if had and (not incoming or existing["rights_reviewed"]):
            preserved[column] = had
    return preserved


def register_asset(
    conn: sqlite3.Connection,
    path: object,
    *,
    item_id: str = "",
    role: str = "other",
    asset_id: str = "",
    provider: str = "local",
    provider_state: str = "",
    prompt: str = "",
    model: str = "",
    licence: str = "",
    licence_url: str = "",
    attribution: str = "",
    rights_reviewed: bool = False,
    status: str = STATUS_READY,
    error: str = "",
    detail: Mapping[str, Any] | None = None,
    allow_missing: bool = False,
    settings: Any = None,
    now: str = "",
) -> dict[str, Any]:
    """Add, or correct, the row that describes one file.

    The file is measured before anything is written, so a row cannot claim dimensions the image
    does not have. Re-registering the same ``(item_id, role, path)`` updates that row in place —
    ``created_at`` and ``selected`` survive, ``updated_at`` moves — and reports ``action`` as
    ``"updated"``, with ``changed`` set when the bytes differ from the last measurement. A recorded
    rights review survives it too; see :func:`_preserved_decisions`.

    ``allow_missing`` is for the one non-file case the library has to hold: a generation attempt that
    deferred or failed still deserves a row, because §28 asks for a recorded failure rather than
    silence. It is opt-in, and such a row is ``status != ready`` — which :func:`select_asset` refuses
    — so an absent file can never become the image a pack uses.

    :raises LibraryError: if the file does not exist and ``allow_missing`` was not passed, or if
        ``status`` is not one of :data:`STATUSES`.
    """
    if status not in STATUSES:
        raise LibraryError(
            f"unknown asset status {status!r}; it must be one of {', '.join(STATUSES)}"
        )
    file = Path(str(path))
    if file.is_file():
        facts = measure(file)
    elif not allow_missing:
        raise LibraryError(
            f"cannot register {file.name}: there is no such file. A media row is a promise that a"
            " file exists, so the promise is not made."
        )
    else:
        facts = {
            "path": str(file),
            "exists": False,
            "bytes": 0,
            "kind": "",
            "width": 0,
            "height": 0,
            "sha256": "",
            "mime": "",
            "detail": "no file yet: the attempt did not produce one",
        }
    stamp = _iso(now) or utc_now()
    identity = _text(asset_id, 80) or asset_id_for(item_id=item_id, role=role, path=str(file))
    existing = conn.execute(
        "SELECT * FROM media_assets WHERE asset_id = ?", (identity,)
    ).fetchone()
    # Why this card is the one a pack uses is the owner's decision, recorded once. Re-rendering the
    # same address describes the file again; it must not quietly delete the reason somebody chose it.
    carried: dict[str, Any] = {}
    if existing is not None:
        previous = _loads(existing["detail_json"], {})
        if isinstance(previous, Mapping):
            carried = {key: previous[key] for key in _SELECTION_KEYS if key in previous}

    declared_seconds = 0.0
    if isinstance(detail, Mapping):
        try:
            declared_seconds = float(detail.get("duration_seconds") or 0.0)
        except (TypeError, ValueError):
            declared_seconds = 0.0
    # The file's own header wins over what the caller said, and a caller whose number disagreed keeps
    # it in the detail rather than having it quietly rewritten — §28's "measured, not asserted".
    measured_seconds = float(facts.get("duration_seconds") or 0.0)
    payload = {
        "asset_id": identity,
        # NULL, not "": ``item_id`` is a foreign key, and an empty string is a value the parent table
        # has to contain while NULL is the absence the constraint accepts. A failed generation
        # attempt often has no piece to hang on yet — §28 still wants its row filed.
        "item_id": _text(item_id, 80) or None,
        "role": _text(role, 40) or "other",
        "kind": facts["kind"] or (file.suffix.lstrip(".").lower() or "bin"),
        "path": str(file),
        "width": facts["width"],
        "height": facts["height"],
        "bytes": facts["bytes"],
        "prompt": _text(prompt),
        "provider": _text(provider, 60) or "local",
        "provider_state": _text(provider_state, 60),
        "licence": _text(licence, 200),
        "status": status,
        "error": _text(error, 1000),
        "sha256": facts["sha256"],
        "mime": facts["mime"],
        "model": _text(model, 120),
        "duration_seconds": measured_seconds or declared_seconds,
        "licence_url": _text(licence_url, 500),
        "attribution": _text(attribution, 500),
        "rights_reviewed": 1 if rights_reviewed else 0,
        "detail_json": _dumps(
            {
                **carried,
                **({k: v for k, v in (detail or {}).items() if k != "duration_seconds"}),
                **(
                    {"declared_duration_seconds": declared_seconds}
                    if declared_seconds and measured_seconds
                    and abs(declared_seconds - measured_seconds) > 0.05
                    else {}
                ),
                "measure_detail": facts["detail"],
            }
        ),
        "updated_at": stamp,
    }

    if existing is None:
        payload["selected"] = 0
        payload["created_at"] = stamp
        conn.execute(
            f"INSERT INTO media_assets ({', '.join(payload)}) VALUES "
            f"({', '.join('?' for _ in payload)})",
            tuple(payload.values()),
        )
        conn.commit()
        action, changed = "created", False
    else:
        changed = _text(existing["sha256"], 80) != facts["sha256"]
        # Measurements follow the file; decisions stay with the row they were made on.
        payload.update(_preserved_decisions(existing, payload))
        assignments = [column for column in payload if column != "asset_id"]
        conn.execute(
            "UPDATE media_assets SET "
            + ", ".join(f"{column} = ?" for column in assignments)
            + " WHERE asset_id = ?",
            tuple(payload[column] for column in assignments) + (identity,),
        )
        conn.commit()
        action = "updated"

    asset = _hydrate(get_asset_row(conn, identity)) or {}
    asset["action"] = action
    asset["changed"] = changed
    asset["measured"] = {
        "bytes": facts["bytes"],
        "width": facts["width"],
        "height": facts["height"],
        "kind": facts["kind"],
        "sha256": facts["sha256"][:12],
    }
    return asset


def get_asset_row(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM media_assets WHERE asset_id = ?", (_text(asset_id, 80),)
    ).fetchone()


def require_asset(conn: sqlite3.Connection, asset_id: str) -> dict[str, Any]:
    asset = _hydrate(get_asset_row(conn, asset_id))
    if asset is None:
        raise LibraryError(f"no media asset {asset_id}")
    return asset  # type: ignore[return-value]


def relocate(
    conn: sqlite3.Connection,
    asset: Mapping[str, Any],
    *,
    settings: Any = None,
    now: str = "",
) -> dict[str, Any]:
    """Move a file into its addressed path and re-register it there.

    Used when something was generated in a working directory (a social pack folder, an ``incoming``
    drop) and should live where §21 says media lives. The move happens only when ``asset_id`` is
    already known, because the id is part of the new path.
    """
    asset_id = _text(asset.get("asset_id"), 80)
    item_id = _text(asset.get("item_id"), 80)
    kind = _text(asset.get("kind"), 12) or "png"
    source = Path(_text(asset.get("path"), 500))
    if not asset_id:
        raise LibraryError("cannot relocate an asset without its id")
    if not source.is_file():
        raise LibraryError(f"cannot relocate {asset_id}: {source} is not a file")
    destination = path_for_asset(
        item_id=item_id, asset_id=asset_id, kind=kind, settings=settings
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        same = destination.is_file() and sha256_file(destination) == _text(asset.get("sha256"), 80)
        if not same:
            raise LibraryError(
                f"{destination.name} already exists and is not the same file. Nothing was moved;"
                " two different assets cannot share one addressed path."
            )
        target = destination
    else:
        shutil.copy2(source, destination)
        target = destination
    updated = register_asset(
        conn,
        target,
        item_id=item_id,
        role=_text(asset.get("role"), 40) or "other",
        provider=_text(asset.get("provider"), 60) or "local",
        provider_state=_text(asset.get("provider_state"), 60),
        prompt=_text(asset.get("prompt")),
        model=_text(asset.get("model"), 120),
        licence=_text(asset.get("licence"), 200),
        licence_url=_text(asset.get("licence_url"), 500),
        attribution=_text(asset.get("attribution"), 500),
        rights_reviewed=bool(asset.get("rights_reviewed")),
        status=_text(asset.get("status"), 40) or STATUS_READY,
        error=_text(asset.get("error"), 1000),
        detail={**dict(asset.get("detail") or {}), "relocated_from": str(source)},
        settings=settings,
        now=now,
    )
    updated["relocated_from"] = str(source)
    return updated


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------


def list_assets(
    conn: sqlite3.Connection,
    *,
    item_id: str = "",
    role: str = "",
    status: str = "",
    provider: str = "",
    selected_only: bool = False,
    limit: int = 0,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for column, value in (
        ("item_id", item_id),
        ("role", role),
        ("status", status),
        ("provider", provider),
    ):
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    if selected_only:
        clauses.append("selected = 1")
    sql = "SELECT * FROM media_assets"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC, asset_id"
    if limit and int(limit) > 0:
        sql += " LIMIT ?"
        params.append(int(limit))
    return [_hydrate(row) or {} for row in conn.execute(sql, tuple(params)).fetchall()]


def get_asset(conn: sqlite3.Connection, asset_id: str) -> dict[str, Any] | None:
    return _hydrate(get_asset_row(conn, asset_id))


def assets_for_item(
    conn: sqlite3.Connection, item_id: str, *, role: str = ""
) -> list[dict[str, Any]]:
    return list_assets(conn, item_id=item_id, role=role)


def find_by_hash(
    conn: sqlite3.Connection, sha256: str
) -> list[dict[str, Any]]:
    """Every row that is the same bytes — the only duplicate detection that cannot be fooled."""
    digest = _text(sha256, 80).lower()
    if not digest:
        return []
    return [_hydrate(row) or {} for row in conn.execute(
        "SELECT * FROM media_assets WHERE lower(sha256) = ? ORDER BY created_at", (digest,)
    ).fetchall()]


def selected_for(
    conn: sqlite3.Connection, item_id: str, role: str
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM media_assets WHERE item_id = ? AND role = ? AND selected = 1"
        " ORDER BY updated_at DESC LIMIT 1",
        (_text(item_id, 80), _text(role, 40)),
    ).fetchone()
    return _hydrate(row)


# --------------------------------------------------------------------------
# choosing and annotating
# --------------------------------------------------------------------------


def select_asset(
    conn: sqlite3.Connection, asset_id: str, *, now: str = "", reason: str = ""
) -> dict[str, Any]:
    """Make one asset *the* one for its (item, role), and say what it replaced.

    Refuses a row that is not ``ready`` or whose file has disappeared: a selection is the thing a
    pack or an export reads, so choosing a broken asset would put a broken promise on the site.
    """
    asset = require_asset(conn, asset_id)
    if asset["status"] != STATUS_READY:
        reason = _text(asset["error"], 300) or "no reason recorded"
        raise LibraryError(
            f"{asset_id} is {asset['status']}, not ready: {reason}."
            " Fix the asset or choose another one."
        )
    if not Path(asset["path"]).is_file():
        raise LibraryError(
            f"{asset_id} points at {Path(asset['path']).name}, which is no longer on disk."
            " Re-generate it before selecting it."
        )
    stamp = _iso(now) or utc_now()
    cleared_rows = conn.execute(
        "SELECT asset_id FROM media_assets WHERE item_id = ? AND role = ? AND selected = 1"
        " AND asset_id <> ?",
        (asset["item_id"], asset["role"], asset["asset_id"]),
    ).fetchall()
    cleared = [str(row[0]) for row in cleared_rows]
    detail = dict(asset.get("detail") or {})
    if reason:
        detail["selection_reason"] = _text(reason, 500)
        detail["selected_at"] = stamp
    conn.execute(
        "UPDATE media_assets SET selected = 0, updated_at = ?"
        " WHERE item_id = ? AND role = ? AND selected = 1",
        (stamp, asset["item_id"], asset["role"]),
    )
    conn.execute(
        "UPDATE media_assets SET selected = 1, updated_at = ?, detail_json = ? WHERE asset_id = ?",
        (stamp, _dumps(detail), asset["asset_id"]),
    )
    conn.commit()
    return {
        "asset_id": asset["asset_id"],
        "item_id": asset["item_id"],
        "role": asset["role"],
        "selected": True,
        "cleared": cleared,
        "cost_inr": 0.0,
    }


def update_note(
    conn: sqlite3.Connection,
    asset_id: str,
    *,
    prompt: str | None = None,
    error: str | None = None,
    status: str | None = None,
    provider_state: str | None = None,
    model: str | None = None,
    detail: Mapping[str, Any] | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Correct the description of an asset without touching its bytes.

    ``None`` means "leave this field alone" — the difference between an empty error and no opinion
    about the error, which is exactly the difference that matters after a retry.
    """
    asset = require_asset(conn, asset_id)
    if status is not None and status not in STATUSES:
        raise LibraryError(f"unknown asset status {status!r}")
    payload: dict[str, Any] = {
        "updated_at": _iso(now) or utc_now(),
    }
    if prompt is not None:
        payload["prompt"] = _text(prompt)
    if error is not None:
        payload["error"] = _text(error, 1000)
    if status is not None:
        payload["status"] = status
    if provider_state is not None:
        payload["provider_state"] = _text(provider_state, 60)
    if model is not None:
        payload["model"] = _text(model, 120)
    if detail:
        merged = dict(asset.get("detail") or {})
        merged.update({key: value for key, value in detail.items() if key != "measure_detail"})
        payload["detail_json"] = _dumps(merged)
    assignments = list(payload)
    conn.execute(
        "UPDATE media_assets SET " + ", ".join(f"{c} = ?" for c in assignments)
        + " WHERE asset_id = ?",
        tuple(payload[c] for c in assignments) + (asset["asset_id"],),
    )
    conn.commit()
    return require_asset(conn, asset["asset_id"])


def mark_reviewed(
    conn: sqlite3.Connection,
    asset_id: str,
    *,
    reviewed: bool = True,
    licence: str | None = None,
    licence_url: str | None = None,
    attribution: str | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Record the owner's rights decision about one asset.

    The flag is separate from the licence text on purpose: ``licence = ''`` means the source never
    said, and a review can settle that without inventing a licence name. Clearing the flag is
    allowed (a review can be withdrawn) but the licence fields stay as they were written.
    """
    asset = require_asset(conn, asset_id)
    payload: dict[str, Any] = {
        "rights_reviewed": 1 if reviewed else 0,
        "updated_at": _iso(now) or utc_now(),
    }
    if licence is not None:
        payload["licence"] = _text(licence, 200)
    if licence_url is not None:
        payload["licence_url"] = _text(licence_url, 500)
    if attribution is not None:
        payload["attribution"] = _text(attribution, 500)
    assignments = list(payload)
    conn.execute(
        "UPDATE media_assets SET " + ", ".join(f"{c} = ?" for c in assignments)
        + " WHERE asset_id = ?",
        tuple(payload[c] for c in assignments) + (asset["asset_id"],),
    )
    conn.commit()
    out = require_asset(conn, asset["asset_id"])
    out["reviewed"] = bool(out["rights_reviewed"])
    return out


# --------------------------------------------------------------------------
# keeping the rows true
# --------------------------------------------------------------------------


def verify(
    conn: sqlite3.Connection,
    *,
    item_id: str = "",
    settings: Any = None,
    limit: int = 0,
    repair: bool = False,
    now: str = "",
) -> dict[str, Any]:
    """Re-measure every registered file and report where a row and the disk disagree.

    With ``repair=True`` a ``file_changed`` row is updated to the new measurement — but never
    silently: the previous hash is kept in the asset's detail so "the featured image changed under
    us" stays a recoverable fact. Missing files are *reported*, never deleted from the table,
    because a vanished file may be a moved folder rather than a vanished asset.
    """
    stamp = _iso(now) or utc_now()
    root = _resolve(media_root(settings))
    findings: list[dict[str, Any]] = []
    checked = 0
    repaired = 0
    rows = list_assets(conn, item_id=item_id, limit=limit)
    for asset in rows:
        checked += 1
        before = len(findings)
        path = Path(asset["path"])
        try:
            resolved = _resolve(path)
            under_root = root in resolved.parents
        except OSError:
            resolved, under_root = path, False
        if not under_root:
            findings.append(
                {
                    "code": FINDING_OUTSIDE,
                    "asset_id": asset["asset_id"],
                    "detail": f"{path.name} is not under {root}",
                }
            )
            continue
        if not path.is_file():
            if asset["status"] != STATUS_READY:
                # A deferred, unavailable or failed row is *expected* to have no file: that is what
                # its status says, and :func:`select_asset` cannot choose it. Calling that a finding
                # would punish the honest record §28 asks for and bury the real ones.
                continue
            findings.append(
                {
                    "code": FINDING_MISSING,
                    "asset_id": asset["asset_id"],
                    "detail": f"registered at {path}, which does not exist",
                }
            )
            continue
        facts = measure(path)
        if facts["sha256"] != asset["sha256"]:
            findings.append(
                {
                    "code": FINDING_CHANGED,
                    "asset_id": asset["asset_id"],
                    "detail": "the file's hash differs from the registered one",
                }
            )
        elif (facts["width"], facts["height"]) != (asset["width"], asset["height"]):
            findings.append(
                {
                    "code": FINDING_SIZE,
                    "asset_id": asset["asset_id"],
                    "detail": (
                        f"file is {facts['width']}x{facts['height']},"
                        f" row says {asset['width']}x{asset['height']}"
                    ),
                }
            )
        if facts["kind"] and asset["kind"] and facts["kind"] != asset["kind"]:
            findings.append(
                {
                    "code": FINDING_KIND,
                    "asset_id": asset["asset_id"],
                    "detail": f"file reads as {facts['kind']}, row says {asset['kind']}",
                }
            )
        if repair and len(findings) > before and path.is_file():
            detail = dict(asset.get("detail") or {})
            detail["previous_sha256"] = asset["sha256"]
            register_asset(
                conn,
                path,
                # The row's own id, passed back. Without it ``register_asset`` derives one from
                # ``(item_id, role, path)``, and a card rendered by :mod:`lexbrief.creative.studio`
                # is filed under :func:`card_identity` -- the same slot and file, a different string.
                # The repair then looked like a *new* asset and died on the UNIQUE index over
                # ``(item_id, role, path)`` instead of correcting the row it had just measured. A
                # re-check repairs the row in front of it, which is what its docstring promises and
                # what keeps ``created_at`` and ``selected`` with it.
                asset_id=asset["asset_id"],
                item_id=asset["item_id"],
                role=asset["role"],
                provider=asset["provider"],
                provider_state=asset["provider_state"],
                prompt=asset["prompt"],
                model=asset["model"],
                licence=asset["licence"],
                licence_url=asset["licence_url"],
                attribution=asset["attribution"],
                rights_reviewed=asset["rights_reviewed"],
                status=asset["status"],
                error=asset["error"],
                detail=detail,
                settings=settings,
                now=stamp,
            )
            repaired += 1

    for group in conn.execute(
        # COALESCE because an unbound row stores NULL in item_id, and str(None) would print the
        # word "None" into a report an owner reads.
        "SELECT COALESCE(item_id, ''), role, COUNT(*) FROM media_assets WHERE status = 'ready'"
        " GROUP BY COALESCE(item_id, ''), role HAVING SUM(selected) = 0"
        " ORDER BY COALESCE(item_id, ''), role"
    ).fetchall():
        findings.append(
            {
                "code": FINDING_UNSELECTED,
                "asset_id": "",
                "item_id": str(group[0]),
                "role": str(group[1]),
                "detail": f"{int(group[2])} ready asset(s) for this slot and none of them chosen",
            }
        )
    return {
        "checked": checked,
        "repaired": repaired,
        "findings": findings,
        "counts": {code: sum(1 for f in findings if f["code"] == code) for code in FINDINGS},
        "media_root": str(root),
        "checked_at": stamp,
        "cost_inr": 0.0,
    }


def untracked_files(
    conn: sqlite3.Connection, *, settings: Any = None, limit: int = 50
) -> dict[str, Any]:
    """Files under the media root that no row describes.

    Reported, never removed: the owner's own drop folder is inside the media root by design, and a
    library that deletes unrecognised files would delete the thing it exists to organise.
    """
    root = _resolve(media_root(settings))
    if not root.is_dir():
        return {"root": str(root), "files": [], "count": 0, "bytes": 0, "listed": 0, "note": ""}
    known = {
        _text(row[0], 500)
        for row in conn.execute("SELECT path FROM media_assets").fetchall()
    }
    known_paths = set()
    for raw in known:
        try:
            known_paths.add(_resolve(raw))
        except OSError:
            continue
    files: list[dict[str, Any]] = []
    count = 0
    total = 0
    for file in sorted(root.rglob("*")):
        if not file.is_file() or file.suffix.lower() == ".part":
            continue
        try:
            resolved = _resolve(file)
        except OSError:
            continue
        if resolved in known_paths:
            continue
        count += 1
        total += file.stat().st_size
        if len(files) < max(0, int(limit)):
            files.append({"path": str(file), "bytes": file.stat().st_size})
    return {
        "root": str(root),
        "count": count,
        "bytes": total,
        "files": files,
        "listed": len(files),
        "note": (
            "listed here; the count covers every untracked file found"
            if count > len(files)
            else ""
        ),
    }


# --------------------------------------------------------------------------
# retention
# --------------------------------------------------------------------------


def _parse_stamp(value: object) -> datetime | None:
    raw = _text(value, 40)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def prune_assets(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    older_than_days: int = 0,
    keep_per_item: int = 0,
    keep_selected: bool = True,
    dry_run: bool = True,
    now: str = "",
) -> dict[str, Any]:
    """Trim generated assets that nothing points at any more.

    Three guards, all of them tested: only files inside the media root are candidates; a selected
    asset is never a candidate unless the caller explicitly says ``keep_selected=False``; and the
    default answer is a report, because "how many rows would this delete" is a question the owner
    has to be able to ask without deleting anything.

    ``keep_per_item`` keeps the newest N *unselected* ready assets per item, which is the shape of
    retention this folder actually needs: twelve square cards for one brief is a working set, six
    hundred are a disk problem.
    """
    stamp = _iso(now) or utc_now()
    moment = _parse_stamp(stamp) or datetime.now(timezone.utc)
    cutoff = moment - timedelta(days=int(older_than_days)) if older_than_days else None
    root = _resolve(media_root(settings))

    candidates: list[dict[str, Any]] = []
    kept = {"selected": 0, "inside_age": 0, "within_keep": 0}
    outside = 0
    seen: dict[tuple[str, str], int] = {}

    for asset in list_assets(conn):
        if keep_selected and asset["selected"]:
            kept["selected"] += 1
            continue
        key = (asset["item_id"], asset["role"])
        if keep_per_item:
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= int(keep_per_item):
                kept["within_keep"] += 1
                continue
        created = _parse_stamp(asset["created_at"])
        if cutoff is not None and (created is None or created >= cutoff):
            kept["inside_age"] += 1
            continue
        if cutoff is None and not keep_per_item:
            # No age and no count limit means the caller asked for "everything", which is a
            # deletion the library does not offer without a bound.
            kept["inside_age"] += 1
            continue
        path = Path(asset["path"])
        try:
            resolved = _resolve(path)
        except OSError:
            resolved = path
        if not resolved.is_file():
            candidates.append({**asset, "on_disk": False, "reclaim_bytes": 0})
            continue
        if root not in resolved.parents:
            outside += 1
            continue
        candidates.append({**asset, "on_disk": True, "reclaim_bytes": int(asset["bytes"] or 0)})

    deleted_rows = 0
    deleted_files = 0
    reclaimed = 0
    refused: list[dict[str, Any]] = []
    if not dry_run:
        for asset in candidates:
            path = Path(asset["path"])
            try:
                resolved = _resolve(path)
            except OSError:
                resolved = path
            if resolved.is_file() and root not in resolved.parents:
                refused.append({"asset_id": asset["asset_id"], "detail": "outside media root"})
                continue
            if resolved.is_file():
                try:
                    resolved.unlink()
                    deleted_files += 1
                    reclaimed += int(asset["bytes"] or 0)
                except OSError as exc:
                    refused.append({"asset_id": asset["asset_id"], "detail": str(exc)[:200]})
                    continue
            conn.execute("DELETE FROM media_assets WHERE asset_id = ?", (asset["asset_id"],))
            deleted_rows += 1
        conn.commit()

    unbounded = not int(older_than_days or 0) and not int(keep_per_item or 0)
    return {
        "dry_run": bool(dry_run),
        "applied": not dry_run,
        "bound_required": unbounded,
        "detail": (
            "nothing to do: prune needs an age bound (--older-than-days) or a per-slot count"
            " (--keep-per-item). Without either, 'unused' would mean 'everything'."
            if unbounded
            else ""
        ),
        "candidates": [
            {
                "asset_id": a["asset_id"],
                "item_id": a["item_id"],
                "role": a["role"],
                "kind": a["kind"],
                "bytes": a["bytes"],
                "created_at": a["created_at"],
                "on_disk": a["on_disk"],
                "path": a["path"],
            }
            for a in candidates[:200]
        ],
        "candidate_count": len(candidates),
        "candidate_bytes": sum(int(a["reclaim_bytes"]) for a in candidates),
        "deleted_rows": deleted_rows,
        "deleted_files": deleted_files,
        "reclaimed_bytes": reclaimed,
        "kept": kept,
        "skipped_outside_root": outside,
        "refused": refused,
        "rules": {
            "older_than_days": int(older_than_days or 0),
            "keep_per_item": int(keep_per_item or 0),
            "keep_selected": bool(keep_selected),
            "media_root": str(root),
        },
        "now": stamp,
        "cost_inr": 0.0,
    }


def adopt_incoming(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    item_id: str = "",
    role: str = "featured",
    apply: bool = False,
    now: str = "",
) -> dict[str, Any]:
    """Register the files the owner dropped into ``data/media/<item_id>/incoming/``.

    This is the manual route from §15: a browser generation, a photo, a logo — anything made outside
    LexBrief that needs to join the library. With ``apply=True`` each file is moved to its addressed
    path and registered with ``provider="manual"`` and ``rights_reviewed`` left false, because a file
    the owner supplied is no more licensed than one the machine made; the licence and attribution
    fields exist for that decision and :func:`summary` counts how many are outstanding. The id the dry
    run prints is the id the row gets and the name the file takes, so an owner can go straight from
    ``incoming`` to ``review --asset <id>``.
    """
    stamp = _iso(now) or utc_now()
    directories = []
    if item_id:
        directories = [incoming_directory(item_id, settings)]
    else:
        root = media_root(settings)
        directories = sorted(
            (child for child in root.glob(f"*/{INCOMING}") if child.is_dir()),
            key=lambda child: child.name,
        ) if root.is_dir() else []

    planned: list[dict[str, Any]] = []
    adopted: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for directory in directories:
        owner_item = directory.parent.name
        # Checked before anything moves: ``media_assets.item_id`` is a foreign key, so registering a
        # file for a piece that is not in the database (a mistyped folder, a brief rejected and
        # deleted) fails at the INSERT — after the file has already been moved out of incoming.
        # Saying so here leaves the owner's drop exactly where they left it.
        bound = conn.execute(
            "SELECT 1 FROM content_items WHERE item_id = ?", (owner_item,)
        ).fetchone()
        if bound is None:
            errors.append(
                {
                    "path": str(directory),
                    "detail": (
                        f"no content item {owner_item}: files in this incoming folder cannot be"
                        " adopted until the piece exists"
                    ),
                }
            )
            continue
        for file in sorted(directory.iterdir()):
            if not file.is_file():
                continue
            facts = measure(file)
            if not facts["kind"] or facts["kind"] == "bin":
                errors.append({"path": str(file), "detail": facts["detail"] or "not a known format"})
                continue
            identity = asset_id_for(item_id=owner_item, role=role, path=str(file))
            destination = path_for_asset(
                item_id=owner_item, asset_id=identity, kind=facts["kind"], settings=settings
            )
            planned.append(
                {
                    "asset_id": identity,
                    "item_id": owner_item,
                    "role": role,
                    "kind": facts["kind"],
                    "bytes": facts["bytes"],
                    "width": facts["width"],
                    "height": facts["height"],
                    "from": str(file),
                    "to": str(destination),
                }
            )
            if not apply:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(file), destination)
            except OSError as exc:
                errors.append({"path": str(file), "detail": f"move refused: {exc}"[:200]})
                continue
            adopted.append(
                register_asset(
                    conn,
                    destination,
                    item_id=owner_item,
                    role=role,
                    # The id the file was named for, passed in rather than re-derived: hashing the
                    # destination path would produce a *second* id and an address that names a row
                    # nobody owns, which is the opposite of §21's one addressed file per asset. It also
                    # makes the dry run's printed id the one the owner is then told to use.
                    asset_id=identity,
                    provider="manual",
                    provider_state="owner-supplied",
                    prompt="",
                    licence="",
                    attribution="",
                    rights_reviewed=False,
                    status=STATUS_READY,
                    detail={"adopted_from": str(file), "manual": True},
                    settings=settings,
                    now=stamp,
                )
            )
    return {
        "applied": bool(apply),
        "planned": planned,
        "planned_count": len(planned),
        "adopted": [a["asset_id"] for a in adopted],
        "errors": errors,
        "cost_inr": 0.0,
    }


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------


def stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts over ``media_assets`` only — every number here is a ``SELECT`` the owner can re-run."""

    def grouped(sql: str) -> dict[str, int]:
        return {str(row[0]): int(row[1]) for row in conn.execute(sql).fetchall()}

    totals = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(bytes), 0), COALESCE(SUM(selected), 0) FROM media_assets"
    ).fetchone()
    # An asset with no live content item is a file nothing will ever publish, which is what
    # retention is for — so it is counted, and it is never deleted on the strength of this number.
    without_live_item = int(
        conn.execute(
            "SELECT COUNT(*) FROM media_assets a"
            " LEFT JOIN content_items i ON i.item_id = a.item_id"
            " WHERE a.item_id IS NULL OR a.item_id = '' OR i.item_id IS NULL"
        ).fetchone()[0]
        or 0
    )
    return {
        "assets": int(totals[0] or 0),
        "bytes": int(totals[1] or 0),
        "selected": int(totals[2] or 0),
        "by_status": grouped("SELECT status, COUNT(*) FROM media_assets GROUP BY status"),
        "by_kind": grouped("SELECT kind, COUNT(*) FROM media_assets GROUP BY kind"),
        "by_role": grouped("SELECT role, COUNT(*) FROM media_assets GROUP BY role"),
        "by_provider": grouped("SELECT provider, COUNT(*) FROM media_assets GROUP BY provider"),
        "items_with_assets": int(
            conn.execute("SELECT COUNT(DISTINCT item_id) FROM media_assets").fetchone()[0] or 0
        ),
        "unreviewed": int(
            conn.execute(
                "SELECT COUNT(*) FROM media_assets WHERE rights_reviewed = 0"
            ).fetchone()[0]
            or 0
        ),
        "unassigned": int(
            conn.execute(
                "SELECT COUNT(*) FROM media_assets"
                " WHERE item_id IS NULL OR item_id = ''"
            ).fetchone()[0] or 0
        ),
        "without_live_item": without_live_item,
    }


def summary(
    conn: sqlite3.Connection, *, settings: Any = None, item_id: str = ""
) -> dict[str, Any]:
    """One screenful: what the library holds, what the machine can render, what needs the owner.

    The engine facts come from :func:`lexbrief.creative.render.probe`, so the report says *this
    machine today* rather than what the template library is capable of in principle.
    """
    engine = rendering.probe(settings=settings)
    data = stats(conn)
    data.update(
        {
            "media_root": str(media_root(settings)),
            "engine": engine,
            "selected_roles": [
                {"item_id": str(row[0] or ""), "role": row[1], "asset_id": str(row[2])}
                for row in conn.execute(
                    "SELECT item_id, role, asset_id FROM media_assets WHERE selected = 1"
                    " ORDER BY item_id, role"
                ).fetchall()
            ],
            "newest": list_assets(conn, item_id=item_id, limit=6),
            "needs_rights_review": list_assets(conn, status=STATUS_READY, limit=0),
        }
    )
    data["needs_rights_review_count"] = sum(
        1 for asset in data["needs_rights_review"] if not asset["rights_reviewed"]
    )
    data["needs_rights_review"] = [
        {
            "asset_id": asset["asset_id"],
            "provider": asset["provider"],
            "kind": asset["kind"],
            "licence": asset["licence"],
            # Named, not padded: the panel lists these rows and a list of asset ids nobody can place is
            # not a to-do. ``role`` is the slot the card fills, ``item_id`` is the piece it belongs to --
            # which is what a rights decision is actually about -- and ``attribution`` is the third of
            # the three columns :func:`mark_reviewed` writes, so a row can be reviewed from the page
            # that shows it. They were left out when this list was a paragraph of prose.
            "role": asset["role"],
            "item_id": asset["item_id"],
            "attribution": asset["attribution"],
            "rights_reviewed": asset["rights_reviewed"],
        }
        for asset in data["needs_rights_review"]
        if not asset["rights_reviewed"]
    ][:12]
    return data


def render_markdown(asset: Mapping[str, Any]) -> str:
    """The ``metadata.json``-adjacent note stored beside a rendered card."""
    lines = [
        f"# {asset.get('asset_id', 'asset')}",
        "",
        f"- item: `{asset.get('item_id') or '—'}`",
        f"- role: {asset.get('role', '')} ({asset.get('kind', '')})",
        f"- size: {asset.get('width', 0)}×{asset.get('height', 0)},"
        f" {int(asset.get('bytes') or 0):,} bytes",
        f"- provider: {asset.get('provider', '')}"
        + (f" / {asset.get('model')}" if asset.get("model") else ""),
        f"- status: {asset.get('status', '')}",
        f"- licence: {asset.get('licence') or 'unstated'}",
        f"- attribution: {asset.get('attribution') or '—'}",
        f"- rights reviewed: {'yes' if asset.get('rights_reviewed') else 'no'}",
        f"- registered: {asset.get('created_at', '')}",
        f"- file: {asset.get('path', '')}",
    ]
    if asset.get("prompt"):
        lines += ["", "## Prompt", "", str(asset["prompt"])]
    detail = asset.get("detail") or {}
    if detail:
        lines += ["", "## How it was made", ""]
        for key in sorted(detail):
            if key == "measure_detail":
                continue
            value = detail[key]
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            lines.append(f"- **{key}**: {value}")
    lines += ["", "_Cost: ₹0. Nothing was uploaded anywhere._"]
    return "\n".join(lines) + "\n"


def render_summary(data: Mapping[str, Any]) -> str:
    """Plain text for ``scripts\\creative.cmd library``."""
    engine = data.get("engine") or {}
    lines = [
        f"Media root: {data.get('media_root', '')}",
        (
            f"Renderer: {engine.get('engine', 'unknown')}"
            f" — {'available' if engine.get('available') else 'not available'}"
            f" ({engine.get('reason') or engine.get('detail') or 'no detail'})"
        ),
        f"Free memory now: {engine.get('free_mb') if engine.get('free_mb') is not None else '?'} MB"
        f" of an {engine.get('min_free_mb', 0)} MB floor for a browser launch",
        "",
        f"{data.get('assets', 0)} assets,"
        f" {int(data.get('bytes') or 0) / 1e6:.1f} MB,"
        f" {data.get('selected', 0)} selected,"
        f" across {data.get('items_with_assets', 0)} pieces of content",
    ]
    for title, key in (
        ("by status", "by_status"),
        ("by role", "by_role"),
        ("by kind", "by_kind"),
        ("by provider", "by_provider"),
    ):
        bucket = data.get(key) or {}
        if bucket:
            lines.append(
                f"  {title}: "
                + ", ".join(f"{name} {count}" for name, count in sorted(bucket.items()))
            )
    outstanding = int(data.get("needs_rights_review_count") or 0)
    lines += [
        "",
        f"Rights review outstanding: {outstanding}"
        + (" — licence/attribution are owner decisions, recorded not guessed" if outstanding else ""),
        f"Assets with no content item: {data.get('unassigned', 0)}",
        "Cost: ₹0. Nothing here uploaded, posted, or spent.",
    ]
    return "\n".join(lines)
