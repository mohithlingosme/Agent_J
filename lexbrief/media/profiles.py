"""Export profiles for the two initial video shapes and thumbnail generation.

The handoff (§4.6, MB5-04) asks for export profiles for a 16:9 documentary video and a 9:16 short-form
video, each with configurable resolution, bitrate, frame rate, audio level and caption style. A profile
is a small, strictly validated mapping — it describes the target file, it does not encode anything.
The render worker (:mod:`lexbrief.media.worker`) applies the parts the existing FFmpeg pipeline accepts
(fps, CRF, preset, caption style) and records the rest as profile requirements in the job and QC report.

Thumbnails reuse the existing graphics engine and headless renderer: the ``wide`` card for 16:9 and the
``story`` card for 9:16, drawn from the piece's own stored text, registered in the media library with
a generated provenance record under the ``thumbnail`` role.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from lexbrief.creative import library
from lexbrief.creative import render as rendering
from lexbrief.creative import studio as creative_studio
from lexbrief.creative import templates
from lexbrief.sysinfo import utc_now

ASPECTS: tuple[str, ...] = ("16:9", "9:16")
CAPTION_STYLES: tuple[str, ...] = ("none", "srt", "vtt")
PRESETS: tuple[str, ...] = (
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
)
CONTAINERS: tuple[str, ...] = ("mp4",)
VIDEO_CODECS: tuple[str, ...] = ("h264",)

#: Bounds the validator enforces. Every number is an integer count except loudness, which is LUFS.
LIMITS: dict[str, tuple[float, float]] = {
    "width": (320, 3840),
    "height": (320, 3840),
    "fps": (15, 60),
    "video_bitrate_kbps": (500, 20000),
    "crf": (0, 51),
    "audio_bitrate_kbps": (64, 320),
    "audio_loudness_lufs": (-30.0, -8.0),
}

ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "profile_id",
        "label",
        "aspect",
        "width",
        "height",
        "fps",
        "video_bitrate_kbps",
        "crf",
        "preset",
        "audio_bitrate_kbps",
        "audio_loudness_lufs",
        "caption_style",
        "container",
        "video_codec",
        "audio_codec",
        "thumbnail_template",
    }
)

#: The two initial export profiles. Values are targets, not promises: the QC report says what the
#: finished file actually measures. The pixel sizes match the existing storyboard formats
#: (``explainer-90s`` is 1280x720 and ``shorts-45s`` is 1080x1920), so a default render agrees with
#: its project's canvas; a profile override larger than the project's canvas is reported as a QC
#: resolution failure rather than silently upscaled.
DEFAULT_PROFILES: dict[str, dict[str, Any]] = {
    "documentary_16x9": {
        "profile_id": "documentary_16x9",
        "label": "Documentary — 16:9",
        "aspect": "16:9",
        "width": 1280,
        "height": 720,
        "fps": 30,
        "video_bitrate_kbps": 6000,
        "crf": 23,
        "preset": "medium",
        "audio_bitrate_kbps": 160,
        "audio_loudness_lufs": -14.0,
        "caption_style": "srt",
        "container": "mp4",
        "video_codec": "h264",
        "audio_codec": "aac",
        "thumbnail_template": "wide",
    },
    "short_9x16": {
        "profile_id": "short_9x16",
        "label": "Short-form — 9:16",
        "aspect": "9:16",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "video_bitrate_kbps": 4000,
        "crf": 23,
        "preset": "medium",
        "audio_bitrate_kbps": 128,
        "audio_loudness_lufs": -14.0,
        "caption_style": "srt",
        "container": "mp4",
        "video_codec": "h264",
        "audio_codec": "aac",
        "thumbnail_template": "story",
    },
}

THUMBNAIL_TEMPLATE_BY_ASPECT: dict[str, str] = {"16:9": "wide", "9:16": "story"}


class ProfileError(ValueError):
    """A profile or thumbnail request that fails validation; ``errors`` names every fault."""

    def __init__(self, message: str, *, errors: list[str] | None = None, code: str = "invalid_request"):
        super().__init__(message)
        self.code = code
        self.errors = list(errors or [message])


def _as_int(value: object, name: str, errors: list[str]) -> int:
    if isinstance(value, bool):
        errors.append(f"{name} must be a whole number, not a boolean")
        return 0
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        errors.append(f"{name} must be a whole number")
        return 0
    if isinstance(value, float) and not float(value).is_integer():
        errors.append(f"{name} must be a whole number")
        return 0
    return number


def _as_float(value: object, name: str, errors: list[str]) -> float:
    if isinstance(value, bool):
        errors.append(f"{name} must be a number, not a boolean")
        return 0.0
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        errors.append(f"{name} must be a number")
        return 0.0


def validate_profile(profile: Mapping[str, Any]) -> dict[str, Any]:
    """Return a normalised copy of ``profile``, or raise :class:`ProfileError` listing every fault."""
    if not isinstance(profile, Mapping):
        raise ProfileError("an export profile must be an object", errors=["profile must be an object"])
    errors: list[str] = []
    unknown = sorted(set(profile) - ALLOWED_KEYS)
    if unknown:
        errors.append("unknown field(s): " + ", ".join(unknown))
    profile_id = str(profile.get("profile_id") or "").strip()[:80]
    if not profile_id:
        errors.append("profile_id is required")
    label = str(profile.get("label") or profile_id).strip()[:120]
    aspect = str(profile.get("aspect") or "").strip()
    if aspect not in ASPECTS:
        errors.append(f"aspect must be one of {', '.join(ASPECTS)}")
    width = _as_int(profile.get("width", 0), "width", errors)
    height = _as_int(profile.get("height", 0), "height", errors)
    for name, value in (("width", width), ("height", height)):
        low, high = LIMITS[name]
        if value and not (low <= value <= high):
            errors.append(f"{name} must be between {int(low)} and {int(high)}")
    if width and height and aspect in ASPECTS:
        if aspect == "16:9" and width <= height:
            errors.append("a 16:9 profile must be wider than it is tall")
        if aspect == "9:16" and height <= width:
            errors.append("a 9:16 profile must be taller than it is wide")
    fps = _as_int(profile.get("fps", 0), "fps", errors)
    low, high = LIMITS["fps"]
    if fps and not (low <= fps <= high):
        errors.append(f"fps must be between {int(low)} and {int(high)}")
    bitrate = _as_int(profile.get("video_bitrate_kbps", 0), "video_bitrate_kbps", errors)
    low, high = LIMITS["video_bitrate_kbps"]
    if bitrate and not (low <= bitrate <= high):
        errors.append(f"video_bitrate_kbps must be between {int(low)} and {int(high)}")
    crf = _as_int(profile.get("crf", 0), "crf", errors)
    low, high = LIMITS["crf"]
    if crf and not (low <= crf <= high):
        errors.append(f"crf must be between {int(low)} and {int(high)}")
    preset = str(profile.get("preset") or "").strip().lower()
    if preset not in PRESETS:
        errors.append(f"preset must be one of {', '.join(PRESETS)}")
    audio_bitrate = _as_int(profile.get("audio_bitrate_kbps", 0), "audio_bitrate_kbps", errors)
    low, high = LIMITS["audio_bitrate_kbps"]
    if audio_bitrate and not (low <= audio_bitrate <= high):
        errors.append(f"audio_bitrate_kbps must be between {int(low)} and {int(high)}")
    loudness = _as_float(profile.get("audio_loudness_lufs", 0), "audio_loudness_lufs", errors)
    low, high = LIMITS["audio_loudness_lufs"]
    if loudness and not (low <= loudness <= high):
        errors.append(f"audio_loudness_lufs must be between {int(low)} and {int(high)}")
    caption_style = str(profile.get("caption_style") or "").strip().lower()
    if caption_style not in CAPTION_STYLES:
        errors.append(f"caption_style must be one of {', '.join(CAPTION_STYLES)}")
    container = str(profile.get("container") or "mp4").strip().lower()
    if container not in CONTAINERS:
        errors.append(f"container must be one of {', '.join(CONTAINERS)}")
    video_codec = str(profile.get("video_codec") or "h264").strip().lower()
    if video_codec not in VIDEO_CODECS:
        errors.append(f"video_codec must be one of {', '.join(VIDEO_CODECS)}")
    audio_codec = str(profile.get("audio_codec") or "aac").strip().lower()
    if audio_codec != "aac":
        errors.append("audio_codec must be aac")
    thumbnail_template = str(profile.get("thumbnail_template") or "").strip().lower()
    if not thumbnail_template and aspect in THUMBNAIL_TEMPLATE_BY_ASPECT:
        thumbnail_template = THUMBNAIL_TEMPLATE_BY_ASPECT[aspect]
    if thumbnail_template not in ("wide", "story"):
        errors.append("thumbnail_template must be wide or story")
    if errors:
        raise ProfileError("; ".join(errors), errors=errors)
    return {
        "profile_id": profile_id,
        "label": label,
        "aspect": aspect,
        "width": width,
        "height": height,
        "fps": fps,
        "video_bitrate_kbps": bitrate,
        "crf": crf,
        "preset": preset,
        "audio_bitrate_kbps": audio_bitrate,
        "audio_loudness_lufs": round(loudness, 2),
        "caption_style": caption_style,
        "container": container,
        "video_codec": video_codec,
        "audio_codec": audio_codec,
        "thumbnail_template": thumbnail_template,
    }


def list_profiles() -> list[dict[str, Any]]:
    """The built-in export profiles, validated, in a stable order."""
    return [validate_profile(dict(DEFAULT_PROFILES[key])) for key in ("documentary_16x9", "short_9x16")]


def get_profile(profile_id: str) -> dict[str, Any]:
    key = str(profile_id or "").strip()
    if key not in DEFAULT_PROFILES:
        raise ProfileError(
            f"no export profile {key or '(empty)'}; known profiles: {', '.join(DEFAULT_PROFILES)}",
            code="not_found",
        )
    return validate_profile(dict(DEFAULT_PROFILES[key]))


def resolve_profile(
    profile_id: str = "", overrides: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """A named profile with owner overrides applied, validated as a whole."""
    base = get_profile(profile_id or "documentary_16x9")
    if not overrides:
        return base
    if not isinstance(overrides, Mapping):
        raise ProfileError("profile overrides must be an object", errors=["overrides must be an object"])
    changed = {key: value for key, value in overrides.items() if value is not None and value != ""}
    unknown = sorted(set(changed) - ALLOWED_KEYS)
    if unknown:
        raise ProfileError(f"unknown field(s): {', '.join(unknown)}", errors=[f"unknown field(s): {', '.join(unknown)}"])
    # A profile's identity does not change through an override.
    changed.pop("profile_id", None)
    return validate_profile({**base, **changed})


# --------------------------------------------------------------------------
# thumbnails
# --------------------------------------------------------------------------


def _piece(conn: Any, *, item_id: str = "", brief_id: str = "", settings: Any = None) -> dict[str, Any]:
    try:
        return creative_studio.values_for_item(conn, item_id=item_id, brief_id=brief_id)
    except creative_studio.StudioError as exc:
        raise ProfileError(str(exc), code="not_found") from None


def _thumbnail_target(
    piece: Mapping[str, Any], *, aspect: str, settings: Any = None
) -> tuple[str, str, str, Path]:
    template_name = THUMBNAIL_TEMPLATE_BY_ASPECT.get(aspect)
    if not template_name:
        raise ProfileError(f"aspect must be one of {', '.join(ASPECTS)}")
    asset_id = library.card_identity(
        item_id=piece["item_id"], role="thumbnail", template_name=f"thumbnail-{template_name}"
    )
    destination = library.path_for_asset(
        item_id=piece["item_id"], asset_id=asset_id, kind="png", settings=settings
    )
    return template_name, asset_id, str(destination), destination


def plan_thumbnail(
    conn: Any,
    *,
    item_id: str = "",
    brief_id: str = "",
    aspect: str = "16:9",
    settings: Any = None,
) -> dict[str, Any]:
    """What a thumbnail render would draw, without drawing it."""
    piece = _piece(conn, item_id=item_id, brief_id=brief_id, settings=settings)
    template_name, asset_id, path, destination = _thumbnail_target(
        piece, aspect=aspect, settings=settings
    )
    tpl = templates.template(template_name)
    drawable = bool(piece.get("drawable"))
    return {
        "kind": "thumbnail-plan",
        "applied": False,
        "item_id": piece["item_id"],
        "brief_id": piece.get("brief_id", ""),
        "aspect": aspect,
        "template": tpl.id,
        "size": [tpl.width, tpl.height],
        "asset_id": asset_id,
        "path": path,
        "exists": destination.is_file(),
        "drawable": drawable,
        "status": "planned" if drawable else "skipped",
        "detail": "" if drawable else (
            f"nothing to draw for {piece['item_id'] or brief_id}: the stored piece has no headline,"
            " no lead and no figures"
        ),
        "registered": bool(library.get_asset(conn, asset_id)),
        "cost_inr": 0.0,
    }


def make_thumbnail(
    conn: Any,
    *,
    item_id: str = "",
    brief_id: str = "",
    aspect: str = "16:9",
    settings: Any = None,
    apply: bool = True,
    scale: float = 1.0,
    select: bool = True,
    screenshot: Callable[..., bytes] | None = None,
    timeout_ms: int = 15000,
    now: str = "",
) -> dict[str, Any]:
    """Render and register the thumbnail for one aspect, or report why nothing was drawn."""
    if aspect not in ASPECTS:
        raise ProfileError(f"aspect must be one of {', '.join(ASPECTS)}")
    if not apply:
        return plan_thumbnail(conn, item_id=item_id, brief_id=brief_id, aspect=aspect, settings=settings)
    piece = _piece(conn, item_id=item_id, brief_id=brief_id, settings=settings)
    template_name, asset_id, path, destination = _thumbnail_target(
        piece, aspect=aspect, settings=settings
    )
    out: dict[str, Any] = {
        "kind": "thumbnail-render",
        "applied": False,
        "item_id": piece["item_id"],
        "brief_id": piece.get("brief_id", ""),
        "aspect": aspect,
        "template": template_name,
        "asset_id": asset_id,
        "path": path,
        "status": "skipped",
        "detail": "",
        "asset": None,
        "created": False,
        "cost_inr": 0.0,
        "made_at": str(now or utc_now()),
    }
    if not piece.get("drawable"):
        out["detail"] = (
            f"nothing to draw for {piece['item_id'] or brief_id}: the stored piece has no headline,"
            " no lead and no figures"
        )
        return out
    values = templates.values_from_brief(
        {
            "headline": piece.get("headline"),
            "domain": piece.get("domain"),
            "lead": piece.get("lead"),
            "why_it_matters": piece.get("why_it_matters"),
            "numbers": piece.get("numbers") or [],
            "quotes": piece.get("quotes") or [],
        },
        template_name=template_name,
        source_line=str(piece.get("source_line") or ""),
    )
    drawn = templates.card(values, template_name=template_name)
    outcome = rendering.render_svg(
        drawn.svg,
        destination,
        width=int(drawn.width),
        height=int(drawn.height),
        scale=scale,
        settings=settings,
        screenshot=screenshot,
        timeout_ms=timeout_ms,
    )
    from lexbrief.media import assets as media_assets

    detail = media_assets.generated_provenance(
        "local-graphics",
        source=f"thumbnail card drawn on this machine from item {piece['item_id']}'s stored text",
        licence_basis=creative_studio.LOCAL_LICENCE,
        permitted_uses=("thumbnail", "platform preview image"),
    ) | {
        "template": drawn.template,
        "aspect": aspect,
        "palette": drawn.palette,
        "used": drawn.used,
        "omitted": drawn.omitted,
        "fit": drawn.fit,
        "alt": templates.alt_text(drawn, piece.get("headline") or ""),
        "engine": outcome.engine,
        "seconds": outcome.seconds,
        "scale": float(scale) or 1.0,
        "declared": [drawn.width, drawn.height],
        "item_state": piece.get("state", ""),
        "brief_id": piece.get("brief_id", ""),
    }
    asset = library.register_asset(
        conn,
        destination,
        item_id=piece["item_id"],
        role="thumbnail",
        asset_id=asset_id,
        provider="local-graphics",
        provider_state=outcome.status,
        prompt="",
        model=drawn.template,
        licence=creative_studio.LOCAL_LICENCE,
        status=outcome.status,
        error="" if outcome.ok else outcome.detail,
        rights_reviewed=False,
        allow_missing=not outcome.ok,
        detail=detail,
        settings=settings,
        now=str(now or utc_now()),
    )
    created = asset.get("action") == "created"
    chosen = None
    if outcome.ok and select and not asset["selected"]:
        already = library.selected_for(conn, piece["item_id"], "thumbnail")
        if already is None:
            chosen = library.select_asset(
                conn,
                asset["asset_id"],
                now=str(now or utc_now()),
                reason=f"first ready {aspect} thumbnail for this item",
            )
            if chosen:
                asset = library.get_asset(conn, asset["asset_id"]) or asset
    out.update(
        {
            "applied": True,
            "status": outcome.status,
            "detail": outcome.detail,
            "asset": asset,
            "created": created,
            "bytes": int(outcome.bytes or 0),
            "width": int(outcome.width or 0),
            "height": int(outcome.height or 0),
            "engine": outcome.engine,
            "seconds": outcome.seconds,
            "selected": bool(asset["selected"]),
            "newly_selected": bool(chosen),
        }
    )
    return out
