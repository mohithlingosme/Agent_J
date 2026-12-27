"""Asset provenance, new media roles, campaign association, search, filter and preview.

This sits on top of :mod:`lexbrief.creative.library` and adds no table and no schema version: the
provenance record and the campaign link live inside the existing ``detail_json`` column, and
:func:`lexbrief.creative.library.register_asset` now carries both across a re-registration.

The rule from the handoff (§4.7) is enforced in code: **every external asset must state its source,
licence or permission basis, restrictions, acquisition date and permitted uses.** Locally generated
assets (drawn here, synthesised here, assembled here) get a generated provenance record automatically,
because their source is this machine; external assets cannot be marked complete until a person records
all five fields.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

from lexbrief.creative import library
from lexbrief.studio import audit, campaigns
from lexbrief.sysinfo import utc_now

PROVENANCE_FIELDS: tuple[str, ...] = (
    "source",
    "licence_basis",
    "restrictions",
    "acquired_at",
    "permitted_uses",
)

#: Providers that mean "made on this machine from the platform's own material".
LOCAL_PROVIDERS: frozenset[str] = frozenset(
    {"local", "local-graphics", "piper", "ffmpeg", "formats-v1", "deterministic", ""}
)

#: Roles added in Phase 5 with the format each normally holds.
NEW_ASSET_TYPES: dict[str, dict[str, str]] = {
    "voice_over": {"label": "Voice-over", "kind": "wav", "platform": "documentary"},
    "captions": {"label": "Captions", "kind": "srt", "platform": "documentary / short"},
    "video_export": {"label": "Video export", "kind": "mp4", "platform": "16:9 / 9:16"},
}


class MediaError(ValueError):
    """A refused media-library operation; ``code`` lets an API map it to a status."""

    def __init__(
        self, message: str, *, code: str = "invalid_request", errors: Iterable[str] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.errors = list(errors or [])


def _text(value: object, limit: int = 500) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _uses(value: object) -> list[str]:
    if isinstance(value, str):
        parts = [part.strip() for part in value.replace(";", ",").split(",")]
    elif isinstance(value, Iterable) and not isinstance(value, (bytes, Mapping)):
        parts = [str(part).strip() for part in value]
    else:
        parts = []
    seen: list[str] = []
    for part in parts:
        clean = part[:80]
        if clean and clean.lower() not in {item.lower() for item in seen}:
            seen.append(clean)
    return seen[:20]


def _detail(asset: Mapping[str, Any]) -> dict[str, Any]:
    raw = asset.get("detail")
    return dict(raw) if isinstance(raw, Mapping) else {}


def generated_provenance(
    provider: str,
    *,
    source: str,
    licence_basis: str,
    restrictions: str = "none stated beyond the platform licence",
    permitted_uses: Iterable[str] = (),
    acquired_at: str = "",
    external: bool = False,
) -> dict[str, Any]:
    """The provenance record for something this platform produced itself."""
    return {
        "provenance": {
            "source": _text(source),
            "licence_basis": _text(licence_basis),
            "restrictions": _text(restrictions),
            "acquired_at": _text(acquired_at) or utc_now(),
            "permitted_uses": _uses(permitted_uses) or ["editorial use on LexBrief channels"],
            "external": bool(external),
            "provider": _text(provider, 60),
        }
    }


def is_external(asset: Mapping[str, Any]) -> bool:
    record = _detail(asset).get("provenance")
    if isinstance(record, Mapping) and "external" in record:
        return bool(record.get("external"))
    return _text(asset.get("provider"), 60).lower() not in LOCAL_PROVIDERS


def provenance_of(asset: Mapping[str, Any]) -> dict[str, Any]:
    record = _detail(asset).get("provenance")
    return dict(record) if isinstance(record, Mapping) else {}


def provenance_missing(asset: Mapping[str, Any]) -> list[str]:
    """Which of the five required fields an external asset has not stated yet."""
    if not is_external(asset):
        return []
    record = provenance_of(asset)
    missing: list[str] = []
    for field in ("source", "licence_basis", "restrictions", "acquired_at"):
        if not _text(record.get(field)):
            missing.append(field)
    if not _uses(record.get("permitted_uses")):
        missing.append("permitted_uses")
    return missing


def provenance_complete(asset: Mapping[str, Any]) -> bool:
    return not provenance_missing(asset)


def record_provenance(
    conn: sqlite3.Connection,
    asset_id: str,
    *,
    source: str = "",
    licence_basis: str = "",
    restrictions: str = "",
    acquired_at: str = "",
    permitted_uses: object = (),
    external: bool | None = None,
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """Record or correct the provenance of one asset, refusing an incomplete external record."""
    try:
        asset = library.require_asset(conn, asset_id)
    except library.LibraryError as exc:
        raise MediaError(str(exc), code="not_found") from None
    record = {
        "source": _text(source),
        "licence_basis": _text(licence_basis),
        "restrictions": _text(restrictions),
        "acquired_at": _text(acquired_at),
        "permitted_uses": _uses(permitted_uses),
        "external": bool(is_external(asset) if external is None else external),
        "provider": _text(asset.get("provider"), 60),
        "recorded_at": _text(now) or utc_now(),
        "recorded_by": _text(actor, 80) or "owner",
    }
    probe = {"provider": asset.get("provider"), "detail": {"provenance": record}}
    missing = provenance_missing(probe)
    if missing:
        raise MediaError(
            "an external asset needs source, licence_basis, restrictions, acquired_at and "
            "permitted_uses; missing: " + ", ".join(missing),
            code="provenance_required",
        )
    if len(record["source"]) > 400 or len(record["licence_basis"]) > 400:
        raise MediaError("source and licence_basis are limited to 400 characters")
    detail = _detail(asset)
    detail["provenance"] = record
    stamp = _text(now) or utc_now()
    conn.execute(
        "UPDATE media_assets SET detail_json = ?, updated_at = ? WHERE asset_id = ?",
        (json.dumps(detail, ensure_ascii=False), stamp, asset["asset_id"]),
    )
    audit.record(
        conn,
        "media.asset.provenance_recorded",
        actor=actor,
        entity_type="media_asset",
        entity_id=asset["asset_id"],
        detail={"external": record["external"], "source": record["source"][:200]},
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return library.require_asset(conn, asset["asset_id"])


def require_provenance(conn: sqlite3.Connection, asset_id: str) -> dict[str, Any]:
    """Return the asset or raise when an external asset's provenance is incomplete."""
    try:
        asset = library.require_asset(conn, asset_id)
    except library.LibraryError as exc:
        raise MediaError(str(exc), code="not_found") from None
    missing = provenance_missing(asset)
    if missing:
        raise MediaError(
            f"asset {asset_id} is external and is missing provenance: " + ", ".join(missing),
            code="provenance_required",
        )
    return asset


def link_campaign(
    conn: sqlite3.Connection,
    asset_id: str,
    campaign_id: str,
    *,
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """Associate (or clear) the campaign an asset belongs to."""
    try:
        asset = library.require_asset(conn, asset_id)
    except library.LibraryError as exc:
        raise MediaError(str(exc), code="not_found") from None
    target = _text(campaign_id, 120)
    if target and campaigns.get_campaign(conn, target) is None:
        raise MediaError(f"no campaign {target}", code="not_found")
    detail = _detail(asset)
    if target:
        detail["campaign_id"] = target
    else:
        detail.pop("campaign_id", None)
    stamp = _text(now) or utc_now()
    conn.execute(
        "UPDATE media_assets SET detail_json = ?, updated_at = ? WHERE asset_id = ?",
        (json.dumps(detail, ensure_ascii=False), stamp, asset["asset_id"]),
    )
    audit.record(
        conn,
        "media.asset.campaign_linked",
        actor=actor,
        entity_type="media_asset",
        entity_id=asset["asset_id"],
        detail={"campaign_id": target},
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return library.require_asset(conn, asset["asset_id"])


def campaign_of(asset: Mapping[str, Any]) -> str:
    return _text(_detail(asset).get("campaign_id"), 120)


def assets_for_campaign(
    conn: sqlite3.Connection, campaign_id: str, *, limit: int = 0
) -> list[dict[str, Any]]:
    target = _text(campaign_id, 120)
    if not target:
        return []
    return search_assets(conn, campaign_id=target, limit=limit)


def _haystack(asset: Mapping[str, Any]) -> str:
    prov = provenance_of(asset)
    parts = [
        asset.get("asset_id"),
        asset.get("role"),
        asset.get("kind"),
        asset.get("provider"),
        asset.get("path"),
        asset.get("prompt"),
        asset.get("licence"),
        asset.get("attribution"),
        campaign_of(asset),
        prov.get("source"),
        prov.get("licence_basis"),
        prov.get("restrictions"),
        " ".join(_uses(prov.get("permitted_uses"))),
    ]
    return " ".join(str(part or "") for part in parts).lower()


def search_assets(
    conn: sqlite3.Connection,
    *,
    query: str = "",
    item_id: str = "",
    role: str = "",
    kind: str = "",
    campaign_id: str = "",
    provider: str = "",
    status: str = "",
    selected_only: bool = False,
    rights_reviewed: bool | None = None,
    provenance: str = "",
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Search and filter the media library, including provenance fields and campaign ids.

    ``provenance`` accepts ``complete`` (external with all five fields or local), ``missing``
    (external missing at least one field), ``external`` or ``local``.
    """
    rows = library.list_assets(
        conn,
        item_id=item_id,
        role=role,
        status=status,
        provider=provider,
        selected_only=selected_only,
    )
    tokens = [token for token in str(query or "").lower().split() if token]
    wanted_kind = _text(kind, 20).lower()
    wanted_campaign = _text(campaign_id, 120)
    mode = _text(provenance, 20).lower()
    out: list[dict[str, Any]] = []
    for asset in rows:
        if wanted_kind and _text(asset.get("kind"), 20).lower() != wanted_kind:
            continue
        if wanted_campaign and campaign_of(asset) != wanted_campaign:
            continue
        if rights_reviewed is not None and bool(asset.get("rights_reviewed")) != bool(rights_reviewed):
            continue
        external = is_external(asset)
        if mode == "complete" and not provenance_complete(asset):
            continue
        if mode == "missing" and not (external and not provenance_complete(asset)):
            continue
        if mode == "external" and not external:
            continue
        if mode == "local" and external:
            continue
        if tokens:
            hay = _haystack(asset)
            if any(token not in hay for token in tokens):
                continue
        out.append(asset)
        if limit and int(limit) > 0 and len(out) >= int(limit):
            break
    return out


def preview_asset(
    conn: sqlite3.Connection, asset_id: str, *, settings: Any = None
) -> dict[str, Any]:
    """Everything a preview needs, without rendering or opening the network."""
    try:
        asset = library.require_asset(conn, asset_id)
    except library.LibraryError as exc:
        raise MediaError(str(exc), code="not_found") from None
    path = Path(str(asset.get("path") or ""))
    exists = path.is_file()
    kind = _text(asset.get("kind"), 20).lower()
    if kind in ("png", "jpg", "gif", "webp", "svg"):
        preview_type = "image"
    elif kind in ("mp4",):
        preview_type = "video"
    elif kind in ("wav", "mp3"):
        preview_type = "audio"
    elif kind in ("srt", "vtt"):
        preview_type = "text"
    else:
        preview_type = "file"
    text_preview = ""
    if exists and preview_type == "text" and library.inside_media_root(path, settings):
        try:
            text_preview = path.read_text(encoding="utf-8", errors="replace")[:600]
        except OSError:
            text_preview = ""
    missing = provenance_missing(asset)
    return {
        "asset_id": asset["asset_id"],
        "item_id": asset.get("item_id") or "",
        "role": asset.get("role", ""),
        "kind": kind,
        "status": asset.get("status", ""),
        "provider": asset.get("provider", ""),
        "path": str(path),
        "file_exists": exists,
        "bytes": int(asset.get("bytes") or 0),
        "width": int(asset.get("width") or 0),
        "height": int(asset.get("height") or 0),
        "duration_seconds": float(asset.get("duration_seconds") or 0),
        "mime": asset.get("mime", ""),
        "sha256": _text(asset.get("sha256"), 80),
        "licence": asset.get("licence", ""),
        "licence_url": asset.get("licence_url", ""),
        "attribution": asset.get("attribution", ""),
        "rights_reviewed": bool(asset.get("rights_reviewed")),
        "campaign_id": campaign_of(asset),
        "provenance": provenance_of(asset),
        "external": is_external(asset),
        "provenance_complete": provenance_complete(asset),
        "provenance_missing": missing,
        "preview_type": preview_type,
        "text_preview": text_preview,
        "media_root": str(library.media_root(settings)),
    }


def provenance_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts of external/local assets and how many external ones still lack provenance."""
    assets = library.list_assets(conn)
    external = [a for a in assets if is_external(a)]
    missing = [a for a in external if provenance_missing(a)]
    by_role: dict[str, int] = {}
    for asset in assets:
        role = _text(asset.get("role"), 40) or "other"
        by_role[role] = by_role.get(role, 0) + 1
    return {
        "total": len(assets),
        "external": len(external),
        "local": len(assets) - len(external),
        "external_complete": len(external) - len(missing),
        "external_missing": len(missing),
        "missing_asset_ids": [a["asset_id"] for a in missing[:50]],
        "by_role": by_role,
        "with_campaign": sum(1 for a in assets if campaign_of(a)),
        "new_asset_types": {key: dict(value) for key, value in NEW_ASSET_TYPES.items()},
    }
