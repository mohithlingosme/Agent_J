"""JSON API for the MohithBrief Studio (MB1-05).

Every response uses the same envelope::

    {"ok": true,  "data": {...}, "error": null}
    {"ok": false, "data": null,  "error": {"code": "...", "message": "...", "details": ...}}

Authentication and CSRF are inherited from the panel guard: a session cookie is required
and every POST must present the session CSRF token in the ``X-CSRF-Token`` header (or as
a ``csrf`` form field). Validation errors never echo the submitted input, so a rejected
secret value is not bounced back into an error message or a log.
"""

from __future__ import annotations

from typing import Any, Literal

from flask import Blueprint, current_app, g, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lexbrief import observability
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_VERSION
from lexbrief.studio import (
    agents,
    audit,
    brand,
    envsettings,
    experiments,
    formats,
    goals,
    knowledge,
    newsroom,
    performance,
    publishing,
    research,
    schedules,
    scoring,
    scripts,
    secrets,
    web,
    workflow,
)

studio_api_bp = Blueprint("studio_api", __name__, url_prefix="/studio/api")


class _ApiError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details


def _ok(data: Any, status: int = 200) -> Any:
    return jsonify({"ok": True, "data": data, "error": None}), status


def _error(code: str, message: str, status: int = 400, details: Any = None) -> Any:
    payload = {"code": code, "message": message}
    if details is not None:
        payload["details"] = details
    return jsonify({"ok": False, "data": None, "error": payload}), status


@studio_api_bp.errorhandler(_ApiError)
def _handle_api_error(exc: _ApiError) -> Any:
    return _error(exc.code, exc.message, exc.status, exc.details)


def _settings() -> Any:
    return current_app.extensions["lexbrief"]["settings"]


def _open():
    return connect(_settings().database_file)


def _json_body() -> dict[str, Any]:
    raw = request.get_data(as_text=True) or ""
    if not raw.strip():
        return {}
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise _ApiError("invalid_json", "request body must be a JSON object", 400)
    return data


def _validate(model: type[BaseModel], payload: dict[str, Any]) -> Any:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        details = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "invalid")),
                "type": str(error.get("type", "value_error")),
            }
            for error in exc.errors(include_url=False)
        ]
        raise _ApiError("validation_error", "the request did not pass validation", 422, details) from None


# -- schemas ----------------------------------------------------------------


class RunStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trigger: Literal["manual"] = "manual"


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    tagline: str | None = None
    positioning: str | None = None
    mission: str | None = None
    voice: dict[str, Any] | None = None
    visual: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> "ProfileUpdate":
        if not any(
            getattr(self, field) is not None
            for field in ("name", "tagline", "positioning", "mission", "voice", "visual")
        ):
            raise ValueError("at least one profile field is required")
        return self


class PillarUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pillar_id: str | None = None
    name: str = Field(min_length=1, max_length=160)
    slug: str | None = None
    description: str = ""
    allocation_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    allocation_soft: bool = True
    active: bool = True


class SecretCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1)
    provider: str = ""
    purpose: str = ""


class SecretRotate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: dict[str, str | None]

    @field_validator("values")
    @classmethod
    def _known_keys(cls, value: dict[str, str | None]) -> dict[str, str | None]:
        if not value:
            raise ValueError("at least one setting is required")
        unknown = sorted(key for key in value if key not in envsettings.KNOWN_KEYS)
        if unknown:
            # Names only: a value for an unknown key is never echoed anywhere.
            raise ValueError("unrecognised settings: " + ", ".join(unknown))
        return value


# -- routes -----------------------------------------------------------------


@studio_api_bp.get("/health")
def api_health() -> Any:
    return _ok({"status": "ok", "schema_version": SCHEMA_VERSION})


@studio_api_bp.get("/metrics")
def api_metrics() -> Any:
    """FR-075: queue, provider, source, connector, cost and security state as one JSON object.

    A read: nothing is fetched, probed, published or priced, and no secret value is returned.
    """
    settings = _settings()
    connection = _open()
    try:
        snapshot = observability.health_snapshot(connection, settings)
    finally:
        connection.close()
    return _ok(snapshot)


@studio_api_bp.get("/dashboard")
def api_dashboard() -> Any:
    settings = _settings()
    connection = _open()
    try:
        snapshot = web.newsroom_snapshot(connection, settings, web.env_path())
    finally:
        connection.close()
    return _ok(snapshot)


@studio_api_bp.post("/newsroom/run")
def api_newsroom_run() -> Any:
    payload = _validate(RunStartRequest, _json_body())
    settings = _settings()
    connection = _open()
    try:
        result = workflow.start_newsroom_run(
            connection,
            actor=g.session.admin_id,
            trigger=payload.trigger,
            settings=settings,
        )
    finally:
        connection.close()
    return _ok(result, 201 if result["created"] else 200)


@studio_api_bp.get("/brand")
def api_brand() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
    finally:
        connection.close()
    if data is None:
        return _ok({"configured": False, "brand": None})
    return _ok({"configured": True, "brand": data})


@studio_api_bp.post("/brand/seed")
def api_brand_seed() -> Any:
    connection = _open()
    try:
        result = brand.seed_brand(connection, actor=g.session.admin_id)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/brand/profile")
def api_brand_profile() -> Any:
    payload = _validate(ProfileUpdate, _json_body())
    changes = {
        key: value
        for key, value in payload.model_dump(exclude_none=True).items()
    }
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            raise _ApiError("brand_not_configured", "load the brand defaults first", 409)
        profile_id = data["profile"]["profile_id"]
        try:
            updated = brand.update_profile(connection, profile_id, actor=g.session.admin_id, **changes)
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok(updated)


@studio_api_bp.post("/brand/pillars")
def api_brand_pillar() -> Any:
    payload = _validate(PillarUpsert, _json_body())
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            raise _ApiError("brand_not_configured", "load the brand defaults first", 409)
        profile_id = data["profile"]["profile_id"]
        try:
            saved = brand.save_pillar(
                connection,
                profile_id,
                actor=g.session.admin_id,
                **payload.model_dump(),
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
        summary = brand.allocation_summary(brand.list_pillars(connection, profile_id))
    finally:
        connection.close()
    return _ok({"pillar": saved, "allocation": summary})


@studio_api_bp.get("/secrets")
def api_secrets() -> Any:
    settings = _settings()
    connection = _open()
    try:
        rows = secrets.list_secrets(connection, settings)
    finally:
        connection.close()
    return _ok({"secrets": rows})


@studio_api_bp.post("/secrets")
def api_secret_set() -> Any:
    payload = _validate(SecretCreate, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            view = secrets.set_secret(
                connection,
                settings,
                payload.name,
                payload.value,
                provider=payload.provider,
                purpose=payload.purpose,
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
        except secrets.SecretVaultError as exc:
            raise _ApiError("vault_unavailable", str(exc), 503) from None
    finally:
        connection.close()
    return _ok(view, 201)


@studio_api_bp.post("/secrets/<name>/rotate")
def api_secret_rotate(name: str) -> Any:
    payload = _validate(SecretRotate, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            view = secrets.rotate_secret(connection, settings, name, payload.value, actor=g.session.admin_id)
        except secrets.SecretNotFound as exc:
            raise _ApiError("not_found", str(exc), 404) from None
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
        except secrets.SecretVaultError as exc:
            raise _ApiError("vault_error", str(exc), 500) from None
    finally:
        connection.close()
    return _ok(view)


@studio_api_bp.post("/secrets/<name>/revoke")
def api_secret_revoke(name: str) -> Any:
    settings = _settings()
    connection = _open()
    try:
        try:
            view = secrets.delete_secret(connection, settings, name, actor=g.session.admin_id)
        except secrets.SecretNotFound as exc:
            raise _ApiError("not_found", str(exc), 404) from None
        except secrets.SecretVaultError as exc:
            raise _ApiError("vault_error", str(exc), 500) from None
    finally:
        connection.close()
    return _ok(view)


@studio_api_bp.get("/settings")
def api_settings() -> Any:
    settings = _settings()
    path = web.env_path()
    connection = _open()
    try:
        chain = audit.verify_chain(connection)
    finally:
        connection.close()
    return _ok(
        {
            "env_path": str(path),
            "rows": envsettings.masked_view(path),
            "summary": envsettings.import_summary(path),
            "checks": envsettings.connection_checks(settings, env_path=path),
            "audit_chain": chain,
        }
    )


@studio_api_bp.post("/settings")
def api_settings_update() -> Any:
    payload = _validate(SettingsUpdate, _json_body())
    path = web.env_path()
    try:
        result = envsettings.update_env_file(path, payload.values, actor=g.session.admin_id)
    except ValueError as exc:
        raise _ApiError("invalid_request", str(exc), 400) from None
    return _ok(result)


# -- research API (Phase 2) ---------------------------------------------------

class SourceUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str | None = None
    name: str = Field(min_length=1, max_length=160)
    url: str = Field(default="", max_length=2048)
    kind: Literal["rss", "html", "manual"] = "rss"
    category: str = Field(default="", max_length=80)
    pillar_slug: str = Field(default="", max_length=80)
    reliability: Literal["primary", "high", "medium", "low", "unrated"] = "unrated"
    reliability_note: str = Field(default="", max_length=500)
    active: bool = True


class ToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool


class TopicDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["save", "reject", "hold", "send_to_research"]
    reason: str = Field(default="", max_length=500)


class TopicScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: dict[str, float] = Field(default_factory=dict)
    editorial_risk: Literal["unrated", "low", "medium", "high"] | None = None
    risk_notes: str | None = Field(default=None, max_length=500)


@studio_api_bp.get("/research/sources")
def api_research_sources() -> Any:
    active_only = request.args.get("active_only", "") in {"1", "true", "yes"}
    connection = _open()
    try:
        sources = research.list_sources(connection, active_only=active_only)
    finally:
        connection.close()
    return _ok({"sources": sources})


@studio_api_bp.post("/research/sources/seed")
def api_research_seed() -> Any:
    connection = _open()
    try:
        result = research.seed_sources(connection, actor=g.session.admin_id)
    finally:
        connection.close()
    return _ok(result, 201 if result["created"] else 200)


@studio_api_bp.post("/research/sources")
def api_research_source_save() -> Any:
    payload = _validate(SourceUpsert, _json_body())
    connection = _open()
    try:
        try:
            source = research.save_source(
                connection,
                source_id=payload.source_id,
                name=payload.name,
                url=payload.url,
                kind=payload.kind,
                category=payload.category,
                pillar_slug=payload.pillar_slug,
                reliability=payload.reliability,
                reliability_note=payload.reliability_note,
                active=payload.active,
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok(source, 200 if payload.source_id else 201)


@studio_api_bp.post("/research/sources/<source_id>/toggle")
def api_research_source_toggle(source_id: str) -> Any:
    payload = _validate(ToggleRequest, _json_body())
    connection = _open()
    try:
        try:
            source = research.set_source_active(
                connection, source_id, payload.active, actor=g.session.admin_id
            )
        except ValueError as exc:
            raise _ApiError("not_found", str(exc), 404) from None
    finally:
        connection.close()
    return _ok(source)


@studio_api_bp.get("/research/topics")
def api_research_topics() -> Any:
    args = request.args
    try:
        limit = int(args.get("limit", "50"))
    except ValueError:
        raise _ApiError("invalid_request", "limit must be an integer", 400) from None
    relevance_raw = args.get("min_relevance", "")
    try:
        min_relevance = float(relevance_raw) if relevance_raw else None
    except ValueError:
        raise _ApiError("invalid_request", "min_relevance must be a number", 400) from None
    connection = _open()
    try:
        try:
            topics = research.list_topics(
                connection,
                pillar=args.get("pillar", ""),
                status=args.get("status", ""),
                min_relevance=min_relevance,
                source_quality=args.get("source_quality", ""),
                date_from=args.get("date_from", ""),
                date_to=args.get("date_to", ""),
                limit=limit,
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok({"topics": topics, "count": len(topics)})


@studio_api_bp.post("/research/topics/<topic_id>/decision")
def api_research_topic_decision(topic_id: str) -> Any:
    payload = _validate(TopicDecision, _json_body())
    connection = _open()
    try:
        if research.get_topic(connection, topic_id) is None:
            raise _ApiError("not_found", f"no topic {topic_id}", 404)
        try:
            topic = research.decide_topic(
                connection,
                topic_id,
                payload.action,
                reason=payload.reason,
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok(topic)


@studio_api_bp.post("/research/topics/<topic_id>/score")
def api_research_topic_score(topic_id: str) -> Any:
    payload = _validate(TopicScoreRequest, _json_body())
    connection = _open()
    try:
        if research.get_topic(connection, topic_id) is None:
            raise _ApiError("not_found", f"no topic {topic_id}", 404)
        try:
            score = scoring.score_topic(
                connection,
                topic_id,
                overrides=payload.overrides,
                editorial_risk=payload.editorial_risk,
                risk_notes=payload.risk_notes,
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok(score)


@studio_api_bp.post("/research/sources/<source_id>/fetch")
def api_research_source_fetch(source_id: str) -> Any:
    connection = _open()
    try:
        if research.get_source(connection, source_id) is None:
            raise _ApiError("not_found", f"no source {source_id}", 404)
        try:
            result = research.collect_from_source(connection, source_id, actor=g.session.admin_id)
        except ValueError as exc:
            raise _ApiError("invalid_request", str(exc), 400) from None
    finally:
        connection.close()
    return _ok(result)


# -- Script Studio ------------------------------------------------------------


class ScriptGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_item_id: str = Field(min_length=1, max_length=120)
    format: str = Field(min_length=1, max_length=40)
    brief_version: int | None = Field(default=None, ge=1)
    topic_id: str = Field(default="", max_length=120)
    campaign_id: str = Field(default="", max_length=120)

    @field_validator("format")
    @classmethod
    def _known_format(cls, value: str) -> str:
        if value not in formats.FORMATS:
            raise ValueError(f"format must be one of: {', '.join(formats.FORMATS)}")
        return value


class ScriptEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=60000)
    note: str = Field(default="", max_length=500)


def _raise_script_error(exc: scripts.ScriptError) -> None:
    if exc.code in {"not_found", "not_a_script"}:
        status, code = 404, "not_found"
    elif exc.code == "conflict":
        status, code = 409, "conflict"
    else:
        status, code = 400, "invalid_request"
    details = exc.errors if exc.errors else None
    raise _ApiError(code, str(exc), status, details)


@studio_api_bp.get("/scripts/briefs")
def api_script_briefs() -> Any:
    connection = _open()
    try:
        briefs = scripts.list_briefs(connection)
    finally:
        connection.close()
    return _ok({"briefs": briefs, "count": len(briefs)})


@studio_api_bp.get("/scripts")
def api_scripts_list() -> Any:
    try:
        limit = int(request.args.get("limit", "100"))
    except ValueError:
        raise _ApiError("invalid_request", "limit must be an integer", 400) from None
    connection = _open()
    try:
        found = scripts.list_scripts(
            connection,
            brief_item_id=request.args.get("brief_item_id", ""),
            limit=limit,
        )
    finally:
        connection.close()
    return _ok({"scripts": found, "count": len(found)})


@studio_api_bp.post("/scripts/generate")
def api_script_generate() -> Any:
    payload = _validate(ScriptGenerateRequest, _json_body())
    connection = _open()
    try:
        try:
            script = scripts.generate_script(
                connection,
                payload.brief_item_id,
                payload.format,
                brief_version=payload.brief_version,
                topic_id=payload.topic_id,
                campaign_id=payload.campaign_id,
                actor=g.session.admin_id,
            )
        except scripts.ScriptError as exc:
            _raise_script_error(exc)
    finally:
        connection.close()
    status = 201 if script["current_version"] == 1 else 200
    return _ok(script, status)


@studio_api_bp.post("/scripts/<item_id>/edit")
def api_script_edit(item_id: str) -> Any:
    payload = _validate(ScriptEditRequest, _json_body())
    connection = _open()
    try:
        try:
            script = scripts.edit_script(
                connection,
                item_id,
                payload.text,
                note=payload.note,
                actor=g.session.admin_id,
            )
        except scripts.ScriptError as exc:
            _raise_script_error(exc)
    finally:
        connection.close()
    return _ok(script)


@studio_api_bp.get("/scripts/<item_id>")
def api_script_get(item_id: str) -> Any:
    connection = _open()
    try:
        try:
            script = scripts.get_script(connection, item_id)
        except scripts.ScriptError as exc:
            _raise_script_error(exc)
    finally:
        connection.close()
    return _ok(script)


@studio_api_bp.get("/scripts/<item_id>/diff")
def api_script_diff(item_id: str) -> Any:
    raw_from = request.args.get("from_version", "")
    raw_to = request.args.get("to_version", "")
    try:
        from_version = int(raw_from)
        to_version = int(raw_to)
    except (TypeError, ValueError):
        raise _ApiError(
            "invalid_request", "from_version and to_version must be integers", 400
        ) from None
    connection = _open()
    try:
        try:
            result = scripts.diff_versions(connection, item_id, from_version, to_version)
        except scripts.ScriptError as exc:
            _raise_script_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/scripts/<item_id>/coverage")
def api_script_coverage(item_id: str) -> Any:
    raw_version = request.args.get("version", "")
    version: int | None = None
    if raw_version:
        try:
            version = int(raw_version)
        except ValueError:
            raise _ApiError("invalid_request", "version must be an integer", 400) from None
    connection = _open()
    try:
        try:
            coverage = scripts.claim_coverage(connection, item_id, version=version)
        except scripts.ScriptError as exc:
            _raise_script_error(exc)
    finally:
        connection.close()
    return _ok(coverage)


# -- Media production (Phase 5) ----------------------------------------------


class ProvenanceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=400)
    licence_basis: str = Field(min_length=1, max_length=400)
    restrictions: str = Field(min_length=1, max_length=400)
    acquired_at: str = Field(min_length=1, max_length=60)
    permitted_uses: str | list[str] = Field(min_length=1)
    external: bool | None = None


class AssetCampaignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(default="", max_length=120)


class RenderJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=120)
    profile_id: str = Field(default="documentary_16x9", max_length=80)
    idempotency_key: str = Field(default="", max_length=120)
    overrides: dict[str, Any] = Field(default_factory=dict)
    stages: list[str] | None = Field(default=None, max_length=8)


def _raise_media_error(exc: Any) -> None:
    code = str(getattr(exc, "code", "invalid_request") or "invalid_request")
    if code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if code == "conflict":
        raise _ApiError("conflict", str(exc), 409) from None
    if code in ("provenance_required",):
        raise _ApiError(code, str(exc), 422) from None
    details = getattr(exc, "errors", None) or None
    raise _ApiError("invalid_request", str(exc), 400, details)


@studio_api_bp.get("/media/tts/providers")
def api_media_tts_providers() -> Any:
    from lexbrief.media import tts

    return _ok(tts.provider_states(_settings()))


@studio_api_bp.get("/media/assets")
def api_media_assets() -> Any:
    from lexbrief.media import assets as media_assets

    try:
        limit = int(request.args.get("limit", "100"))
    except ValueError:
        raise _ApiError("invalid_request", "limit must be an integer", 400) from None
    selected_raw = request.args.get("selected_only", "").strip().lower()
    reviewed_raw = request.args.get("rights_reviewed", "").strip().lower()
    reviewed: bool | None = None
    if reviewed_raw in ("true", "1", "yes"):
        reviewed = True
    elif reviewed_raw in ("false", "0", "no"):
        reviewed = False
    connection = _open()
    try:
        found = media_assets.search_assets(
            connection,
            query=request.args.get("query", ""),
            item_id=request.args.get("item_id", ""),
            role=request.args.get("role", ""),
            kind=request.args.get("kind", ""),
            campaign_id=request.args.get("campaign_id", ""),
            provider=request.args.get("provider", ""),
            status=request.args.get("status", ""),
            selected_only=selected_raw in ("true", "1", "yes"),
            rights_reviewed=reviewed,
            provenance=request.args.get("provenance", ""),
            limit=limit,
        )
    finally:
        connection.close()
    return _ok({"assets": found, "count": len(found)})


@studio_api_bp.get("/media/provenance")
def api_media_provenance_report() -> Any:
    from lexbrief.media import assets as media_assets

    connection = _open()
    try:
        report = media_assets.provenance_report(connection)
    finally:
        connection.close()
    return _ok(report)


@studio_api_bp.get("/media/assets/<asset_id>")
def api_media_asset_get(asset_id: str) -> Any:
    from lexbrief.media import assets as media_assets

    connection = _open()
    try:
        try:
            preview = media_assets.preview_asset(connection, asset_id, settings=_settings())
        except media_assets.MediaError as exc:
            _raise_media_error(exc)
    finally:
        connection.close()
    return _ok(preview)


@studio_api_bp.post("/media/assets/<asset_id>/provenance")
def api_media_asset_provenance(asset_id: str) -> Any:
    from lexbrief.media import assets as media_assets

    payload = _validate(ProvenanceUpdateRequest, _json_body())
    connection = _open()
    try:
        try:
            asset = media_assets.record_provenance(
                connection,
                asset_id,
                source=payload.source,
                licence_basis=payload.licence_basis,
                restrictions=payload.restrictions,
                acquired_at=payload.acquired_at,
                permitted_uses=payload.permitted_uses,
                external=payload.external,
                actor=g.session.admin_id,
            )
        except media_assets.MediaError as exc:
            _raise_media_error(exc)
    finally:
        connection.close()
    return _ok(
        {
            "asset": asset,
            "provenance": media_assets.provenance_of(asset),
            "complete": media_assets.provenance_complete(asset),
        }
    )


@studio_api_bp.post("/media/assets/<asset_id>/campaign")
def api_media_asset_campaign(asset_id: str) -> Any:
    from lexbrief.media import assets as media_assets

    payload = _validate(AssetCampaignRequest, _json_body())
    connection = _open()
    try:
        try:
            asset = media_assets.link_campaign(
                connection, asset_id, payload.campaign_id, actor=g.session.admin_id
            )
        except media_assets.MediaError as exc:
            _raise_media_error(exc)
    finally:
        connection.close()
    return _ok({"asset": asset, "campaign_id": media_assets.campaign_of(asset)})


@studio_api_bp.get("/media/export-profiles")
def api_media_export_profiles() -> Any:
    from lexbrief.media import profiles

    items = profiles.list_profiles()
    return _ok({"profiles": items, "count": len(items)})


@studio_api_bp.get("/media/render-jobs")
def api_media_render_jobs() -> Any:
    from lexbrief.media import worker

    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        raise _ApiError("invalid_request", "limit must be an integer", 400) from None
    connection = _open()
    try:
        jobs = worker.list_render_jobs(
            connection, project_id=request.args.get("project_id", ""), limit=limit
        )
    finally:
        connection.close()
    return _ok({"jobs": jobs, "count": len(jobs)})


@studio_api_bp.post("/media/render-jobs")
def api_media_render_enqueue() -> Any:
    from lexbrief.media import assets as media_assets
    from lexbrief.media import worker

    payload = _validate(RenderJobRequest, _json_body())
    connection = _open()
    try:
        try:
            result = worker.enqueue_render(
                connection,
                payload.project_id,
                profile_id=payload.profile_id,
                idempotency_key=payload.idempotency_key,
                overrides=payload.overrides,
                stages=payload.stages,
                settings=_settings(),
                actor=g.session.admin_id,
            )
        except media_assets.MediaError as exc:
            _raise_media_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.get("/media/render-jobs/<job_id>")
def api_media_render_job_get(job_id: str) -> Any:
    from lexbrief.media import assets as media_assets
    from lexbrief.media import worker

    connection = _open()
    try:
        try:
            job = worker.get_render_job(connection, job_id)
        except media_assets.MediaError as exc:
            _raise_media_error(exc)
    finally:
        connection.close()
    return _ok(job)


@studio_api_bp.get("/media/qc")
def api_media_qc() -> Any:
    from lexbrief.media import worker

    connection = _open()
    try:
        qc = worker.latest_qc(
            connection,
            project_id=request.args.get("project_id", ""),
            item_id=request.args.get("item_id", ""),
        )
    finally:
        connection.close()
    return _ok({"qc": qc})


@studio_api_bp.get("/media/ffmpeg")
def api_media_ffmpeg() -> Any:
    from lexbrief.media import worker

    return _ok(worker.ffmpeg_status(_settings()))


@studio_api_bp.get("/media/remotion")
def api_media_remotion() -> Any:
    from lexbrief.media import remotion

    return _ok(remotion.remotion_decision(_settings()))


# -- Publishing and scheduling (Phase 6) -------------------------------------


class PublishingCapabilityRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(default="", max_length=40)


class PublishingAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(min_length=1, max_length=40)
    account_name: str = Field(min_length=1, max_length=160)
    external_account_id: str = Field(default="", max_length=160)
    secret_ref: str = Field(default="", max_length=80)
    scopes: list[str] | None = Field(default=None, max_length=50)
    detail: dict[str, Any] | None = None


class PublishingAccountDisableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="", max_length=300)


class PublishingPauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(default="", max_length=40)
    reason: str = Field(default="", max_length=400)


class PublishingAutomaticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(min_length=1, max_length=40)
    enabled: bool
    confirm: bool = False
    reason: str = Field(default="", max_length=400)


class PublicationPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(min_length=1, max_length=120)
    platform: str = Field(min_length=1, max_length=40)
    content_item_id: str = Field(default="", max_length=120)
    schedule_at: str = Field(default="", max_length=40)
    schedule_tz: str = Field(default="", max_length=64)
    disclosures: list[str] | None = Field(default=None, max_length=100)
    media_refs: list[Any] | None = Field(default=None, max_length=100)
    account_id: str = Field(default="", max_length=120)
    idempotency_key: str = Field(default="", max_length=120)


class PublicationScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule_at: str = Field(default="", max_length=40)
    schedule_tz: str = Field(default="", max_length=64)


class PublicationCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class PublicationEnqueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_after: str = Field(default="", max_length=40)


class PublicationMarkPostedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=500)


class PublishingRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    now: str = Field(default="", max_length=40)
    limit: int = Field(default=20, ge=1, le=100)


def _raise_publishing_error(exc: publishing.PublishingError) -> None:
    code = str(getattr(exc, "code", "invalid_request") or "invalid_request")
    if code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if code in ("paused", "invalid_state", "conflict"):
        raise _ApiError(code, str(exc), 409, getattr(exc, "errors", None) or None) from None
    if code in ("needs_confirmation", "needs_reason", "approval_required", "needs_correction"):
        raise _ApiError(code, str(exc), 422, getattr(exc, "errors", None) or None) from None
    details = getattr(exc, "errors", None) or None
    raise _ApiError("invalid_request" if code == "invalid_request" else code, str(exc), 400, details)


def _publishing_actor() -> str:
    return str(getattr(getattr(g, "session", None), "admin_id", "") or "owner")


def _publishing_limit(raw: str, default: int, ceiling: int = 500) -> int:
    text = str(raw or "").strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise _ApiError("invalid_request", "limit must be an integer", 400) from None
    if value < 1 or value > ceiling:
        raise _ApiError("invalid_request", f"limit must be between 1 and {ceiling}", 400)
    return value


@studio_api_bp.get("/publishing/capabilities")
def api_publishing_capabilities() -> Any:
    connection = _open()
    try:
        matrix = publishing.capability_matrix(connection)
    finally:
        connection.close()
    return _ok(matrix)


@studio_api_bp.post("/publishing/capabilities/refresh")
def api_publishing_capabilities_refresh() -> Any:
    payload = _validate(PublishingCapabilityRefreshRequest, _json_body())
    actor = _publishing_actor()
    connection = _open()
    try:
        try:
            if payload.platform:
                single = publishing.refresh_capability(
                    connection, payload.platform, actor=actor
                )
                return _ok({"capability": single, "matrix": publishing.capability_matrix(connection)})
            matrix = publishing.capability_matrix(connection, refresh=True, actor=actor)
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"matrix": matrix})


@studio_api_bp.get("/publishing/accounts")
def api_publishing_accounts() -> Any:
    connection = _open()
    try:
        try:
            accounts = publishing.list_accounts(
                connection, platform=request.args.get("platform", "").strip()
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"accounts": accounts, "count": len(accounts)})


@studio_api_bp.post("/publishing/accounts")
def api_publishing_account_register() -> Any:
    payload = _validate(PublishingAccountRequest, _json_body())
    connection = _open()
    try:
        try:
            result = publishing.register_account(
                connection,
                platform=payload.platform,
                account_name=payload.account_name,
                external_account_id=payload.external_account_id,
                secret_ref=payload.secret_ref,
                scopes=payload.scopes,
                detail=payload.detail,
                actor=_publishing_actor(),
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.post("/publishing/accounts/<account_id>/disable")
def api_publishing_account_disable(account_id: str) -> Any:
    payload = _validate(PublishingAccountDisableRequest, _json_body())
    connection = _open()
    try:
        try:
            account = publishing.disable_account(
                connection, account_id, actor=_publishing_actor(), reason=payload.reason
            )
            capability = publishing.evaluate_capability(
                connection, account["platform"], account_id=account["account_id"], probe=False
            ) if account else {}
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"account": account, "capability": capability})


@studio_api_bp.post("/publishing/accounts/<account_id>/enable")
def api_publishing_account_enable(account_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = publishing.enable_account(
                connection, account_id, actor=_publishing_actor()
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/publishing/controls")
def api_publishing_controls() -> Any:
    connection = _open()
    try:
        state = publishing.controls_state(connection)
    finally:
        connection.close()
    return _ok(state)


@studio_api_bp.post("/publishing/controls/pause")
def api_publishing_control_pause() -> Any:
    payload = _validate(PublishingPauseRequest, _json_body())
    connection = _open()
    try:
        try:
            state = publishing.pause_control(
                connection,
                actor=_publishing_actor(),
                reason=payload.reason,
                platform=payload.platform,
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(state)


@studio_api_bp.post("/publishing/controls/resume")
def api_publishing_control_resume() -> Any:
    payload = _validate(PublishingPauseRequest, _json_body())
    connection = _open()
    try:
        try:
            state = publishing.resume_control(
                connection,
                actor=_publishing_actor(),
                reason=payload.reason,
                platform=payload.platform,
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(state)


@studio_api_bp.post("/publishing/controls/automatic")
def api_publishing_control_automatic() -> Any:
    payload = _validate(PublishingAutomaticRequest, _json_body())
    connection = _open()
    try:
        try:
            state = publishing.set_automatic(
                connection,
                payload.platform,
                enabled=payload.enabled,
                actor=_publishing_actor(),
                confirm=payload.confirm,
                reason=payload.reason,
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(state)


@studio_api_bp.get("/publishing/publications")
def api_publishing_publications() -> Any:
    limit = _publishing_limit(request.args.get("limit", "100"), 100)
    connection = _open()
    try:
        rows = publishing.list_publications(
            connection,
            campaign_id=request.args.get("campaign_id", "").strip(),
            platform=request.args.get("platform", "").strip(),
            state=request.args.get("state", "").strip(),
            limit=limit,
        )
        counts = publishing.publication_counts(connection)
    finally:
        connection.close()
    return _ok({"publications": rows, "count": len(rows), "counts": counts})


@studio_api_bp.post("/publishing/publications")
def api_publishing_publication_plan() -> Any:
    payload = _validate(PublicationPlanRequest, _json_body())
    connection = _open()
    try:
        try:
            result = publishing.plan_publication(
                connection,
                payload.campaign_id,
                platform=payload.platform,
                content_item_id=payload.content_item_id,
                schedule_at=payload.schedule_at,
                schedule_tz=payload.schedule_tz,
                disclosures=payload.disclosures,
                media_refs=payload.media_refs,
                account_id=payload.account_id,
                idempotency_key=payload.idempotency_key,
                actor=_publishing_actor(),
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.get("/publishing/publications/<publication_id>")
def api_publishing_publication_get(publication_id: str) -> Any:
    connection = _open()
    try:
        record = publishing.get_publication(connection, publication_id)
        if record is None:
            raise _ApiError("not_found", f"no publication {publication_id}", 404)
    finally:
        connection.close()
    return _ok({"publication": record})


@studio_api_bp.post("/publishing/publications/<publication_id>/validate")
def api_publishing_publication_validate(publication_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = publishing.validate_publication(
                connection, publication_id, actor=_publishing_actor()
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/publishing/publications/<publication_id>/schedule")
def api_publishing_publication_schedule(publication_id: str) -> Any:
    payload = _validate(PublicationScheduleRequest, _json_body())
    connection = _open()
    try:
        try:
            record = publishing.schedule_publication(
                connection,
                publication_id,
                schedule_at=payload.schedule_at,
                schedule_tz=payload.schedule_tz,
                actor=_publishing_actor(),
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"publication": record})


@studio_api_bp.post("/publishing/publications/<publication_id>/cancel")
def api_publishing_publication_cancel(publication_id: str) -> Any:
    payload = _validate(PublicationCancelRequest, _json_body())
    connection = _open()
    try:
        try:
            record = publishing.cancel_publication(
                connection, publication_id, actor=_publishing_actor(), reason=payload.reason
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"publication": record})


@studio_api_bp.post("/publishing/publications/<publication_id>/enqueue")
def api_publishing_publication_enqueue(publication_id: str) -> Any:
    payload = _validate(PublicationEnqueueRequest, _json_body())
    connection = _open()
    try:
        try:
            result = publishing.enqueue_dispatch(
                connection,
                publication_id,
                actor=_publishing_actor(),
                run_after=payload.run_after,
                settings=_settings(),
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.post("/publishing/publications/<publication_id>/dispatch")
def api_publishing_publication_dispatch(publication_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = publishing.dispatch_publication(
                connection, publication_id, actor=_publishing_actor(), settings=_settings()
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/publishing/publications/<publication_id>/verify")
def api_publishing_publication_verify(publication_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = publishing.verify_publication(
                connection, publication_id, actor=_publishing_actor()
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/publishing/publications/<publication_id>/mark-posted")
def api_publishing_publication_mark_posted(publication_id: str) -> Any:
    payload = _validate(PublicationMarkPostedRequest, _json_body())
    connection = _open()
    try:
        try:
            record = publishing.mark_posted(
                connection,
                publication_id,
                actor=_publishing_actor(),
                external_id=payload.external_id,
                url=payload.url,
                note=payload.note,
                settings=_settings(),
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok({"publication": record})


@studio_api_bp.get("/publishing/publications/<publication_id>/manual-package")
def api_publishing_manual_package(publication_id: str) -> Any:
    connection = _open()
    try:
        try:
            package = publishing.manual_package(connection, publication_id)
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(package)


@studio_api_bp.post("/publishing/scheduler/run")
def api_publishing_scheduler_run() -> Any:
    payload = _validate(PublishingRunRequest, _json_body())
    connection = _open()
    try:
        try:
            result = publishing.run_scheduler(
                connection,
                now=payload.now,
                actor=_publishing_actor() if payload.now == "" else "system",
                settings=_settings(),
                limit=payload.limit,
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/publishing/queue/run")
def api_publishing_queue_run() -> Any:
    payload = _validate(PublishingRunRequest, _json_body())
    connection = _open()
    try:
        try:
            result = publishing.run_publish_queue(
                connection,
                settings=_settings(),
                actor="system" if payload.now else _publishing_actor(),
                now=payload.now,
                limit=payload.limit,
            )
        except publishing.PublishingError as exc:
            _raise_publishing_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/publishing/upcoming")
def api_publishing_upcoming() -> Any:
    limit = _publishing_limit(request.args.get("limit", "20"), 20, ceiling=100)
    connection = _open()
    try:
        rows = publishing.upcoming_publications(
            connection, now=request.args.get("now", "").strip(), limit=limit
        )
    finally:
        connection.close()
    return _ok({"publications": rows, "count": len(rows)})


@studio_api_bp.get("/publishing/counts")
def api_publishing_counts() -> Any:
    connection = _open()
    try:
        counts = publishing.publication_counts(connection)
        state = publishing.controls_state(connection)
    finally:
        connection.close()
    return _ok({"counts": counts, "master_paused": bool(state["paused"])})


# -- Analytics and goals (Phase 7) -------------------------------------------


class GoalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    goal_type: Literal["outcome", "operational"] = "operational"
    scope: str = Field(default="brand", max_length=40)
    owner: str = Field(default="owner", max_length=80)
    metric: str = Field(min_length=1, max_length=80)
    unit: str = Field(default="", max_length=40)
    baseline_value: float | None = None
    target_value: float | None = None
    deadline: str = Field(default="", max_length=10)
    measurement_source: str = Field(min_length=1, max_length=300)
    is_demo: bool = False


class GoalUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    goal_type: Literal["outcome", "operational"] | None = None
    scope: str | None = Field(default=None, max_length=40)
    owner: str | None = Field(default=None, max_length=80)
    metric: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)
    baseline_value: float | None = None
    target_value: float | None = None
    deadline: str | None = Field(default=None, max_length=10)
    measurement_source: str | None = Field(default=None, max_length=300)
    is_demo: bool | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> "GoalUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one goal field is required")
        return self


class MeasurementCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float
    method: Literal["api", "manual", "imported"] = "manual"
    period_start: str = Field(default="", max_length=10)
    period_end: str = Field(default="", max_length=10)
    formula: str = Field(default="", max_length=500)
    source_ref: str = Field(default="", max_length=500)
    retrieved_at: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)


class MeasurementFromAnalyticsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str = Field(default="", max_length=80)
    platform: str = Field(default="", max_length=40)
    day_from: str = Field(default="", max_length=10)
    day_to: str = Field(default="", max_length=10)
    notes: str = Field(default="", max_length=2000)


class ExperimentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field(default="", max_length=4000)
    status: Literal["planned", "running", "completed", "abandoned"] = "planned"
    pillar_slug: str = Field(default="", max_length=60)
    format: str = Field(default="", max_length=60)
    platform: str = Field(default="", max_length=30)
    metric: str = Field(default="", max_length=80)
    minimum_n: int = Field(default=5, ge=1, le=100000)
    variant_a: str = Field(default="", max_length=120)
    variant_b: str = Field(default="", max_length=120)
    started_at: str = Field(default="", max_length=10)
    ended_at: str = Field(default="", max_length=10)
    outcome: str = Field(default="", max_length=80)
    conclusion: str = Field(default="", max_length=4000)


class ExperimentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    hypothesis: str | None = Field(default=None, max_length=4000)
    status: Literal["planned", "running", "completed", "abandoned"] | None = None
    pillar_slug: str | None = Field(default=None, max_length=60)
    format: str | None = Field(default=None, max_length=60)
    platform: str | None = Field(default=None, max_length=30)
    metric: str | None = Field(default=None, max_length=80)
    minimum_n: int | None = Field(default=None, ge=1, le=100000)
    variant_a: str | None = Field(default=None, max_length=120)
    variant_b: str | None = Field(default=None, max_length=120)
    started_at: str | None = Field(default=None, max_length=10)
    ended_at: str | None = Field(default=None, max_length=10)
    outcome: str | None = Field(default=None, max_length=80)
    conclusion: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _at_least_one(self) -> "ExperimentUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one experiment field is required")
        return self


def _phase7_actor() -> str:
    session = getattr(g, "session", None)
    return (getattr(session, "admin_id", "") or "owner") if session else "owner"


def _raise_goal_error(exc: goals.GoalError) -> None:
    if exc.code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if exc.code == "conflict":
        raise _ApiError("conflict", str(exc), 409) from None
    raise _ApiError("validation_error", str(exc), 422, exc.errors or None) from None


def _raise_experiment_error(exc: experiments.ExperimentError) -> None:
    if exc.code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if exc.code == "conflict":
        raise _ApiError("conflict", str(exc), 409) from None
    raise _ApiError("validation_error", str(exc), 422, exc.errors or None) from None


def _raise_performance_error(exc: performance.PerformanceError) -> None:
    raise _ApiError("validation_error", str(exc), 422, exc.errors or None) from None


def _int_query(name: str, default: int, *, low: int = 1, high: int = 100000) -> int:
    raw = (request.args.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise _ApiError("validation_error", f"{name} must be a whole number", 422) from None
    if value < low or value > high:
        raise _ApiError("validation_error", f"{name} must be between {low} and {high}", 422)
    return value


@studio_api_bp.get("/goals")
def api_goals_list() -> Any:
    connection = _open()
    try:
        try:
            rows = goals.list_goals(
                connection,
                goal_type=(request.args.get("goal_type") or "").strip(),
                status=(request.args.get("status") or "").strip(),
                include_demo=(request.args.get("include_demo") or "1") != "0",
                limit=_int_query("limit", 200, low=1, high=1000),
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
        summary = goals.goal_summary(connection)
    finally:
        connection.close()
    return _ok({"goals": rows, "count": len(rows), "summary": summary})


@studio_api_bp.post("/goals")
def api_goals_create() -> Any:
    payload = _validate(GoalCreateRequest, _json_body())
    connection = _open()
    try:
        try:
            goal = goals.create_goal(
                connection,
                title=payload.title,
                description=payload.description,
                goal_type=payload.goal_type,
                scope=payload.scope,
                owner=payload.owner,
                metric=payload.metric,
                unit=payload.unit,
                baseline_value=payload.baseline_value,
                target_value=payload.target_value,
                deadline=payload.deadline,
                measurement_source=payload.measurement_source,
                is_demo=payload.is_demo,
                actor=_phase7_actor(),
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok({"goal": goal}, 201)


@studio_api_bp.get("/goals/<goal_id>")
def api_goal_get(goal_id: str) -> Any:
    connection = _open()
    try:
        try:
            goal = goals.get_goal(connection, goal_id)
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok({"goal": goal})


@studio_api_bp.post("/goals/<goal_id>/update")
def api_goal_update(goal_id: str) -> Any:
    payload = _validate(GoalUpdateRequest, _json_body())
    fields = payload.model_dump(exclude_unset=True)
    connection = _open()
    try:
        try:
            goal = goals.update_goal(
                connection, goal_id, actor=_phase7_actor(), **fields
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok({"goal": goal})


@studio_api_bp.post("/goals/<goal_id>/delete")
def api_goal_delete(goal_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = goals.delete_goal(connection, goal_id, actor=_phase7_actor())
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/goals/<goal_id>/measurements")
def api_goal_measurements(goal_id: str) -> Any:
    connection = _open()
    try:
        try:
            rows = goals.list_measurements(
                connection, goal_id, limit=_int_query("limit", 200, low=1, high=1000)
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok({"measurements": rows, "count": len(rows)})


@studio_api_bp.post("/goals/<goal_id>/measurements")
def api_goal_measurement_create(goal_id: str) -> Any:
    payload = _validate(MeasurementCreateRequest, _json_body())
    connection = _open()
    try:
        try:
            result = goals.record_measurement(
                connection,
                goal_id,
                value=payload.value,
                method=payload.method,
                period_start=payload.period_start,
                period_end=payload.period_end,
                formula=payload.formula,
                source_ref=payload.source_ref,
                retrieved_at=payload.retrieved_at,
                notes=payload.notes,
                actor=_phase7_actor(),
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok(result, 201)


@studio_api_bp.post("/goals/<goal_id>/measurements/from-analytics")
def api_goal_measurement_from_analytics(goal_id: str) -> Any:
    payload = _validate(MeasurementFromAnalyticsRequest, _json_body())
    connection = _open()
    try:
        try:
            result = goals.record_from_analytics(
                connection,
                goal_id,
                metric=payload.metric,
                platform=payload.platform,
                day_from=payload.day_from,
                day_to=payload.day_to,
                notes=payload.notes,
                actor=_phase7_actor(),
            )
        except goals.GoalError as exc:
            _raise_goal_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("recorded") else 200)


@studio_api_bp.get("/experiments")
def api_experiments_list() -> Any:
    connection = _open()
    try:
        try:
            rows = experiments.list_experiments(
                connection,
                status=(request.args.get("status") or "").strip(),
                platform=(request.args.get("platform") or "").strip(),
                metric=(request.args.get("metric") or "").strip(),
                limit=_int_query("limit", 200, low=1, high=1000),
            )
        except experiments.ExperimentError as exc:
            _raise_experiment_error(exc)
    finally:
        connection.close()
    return _ok({"experiments": rows, "count": len(rows)})


@studio_api_bp.post("/experiments")
def api_experiments_create() -> Any:
    payload = _validate(ExperimentCreateRequest, _json_body())
    connection = _open()
    try:
        try:
            experiment = experiments.create_experiment(
                connection, actor=_phase7_actor(), **payload.model_dump()
            )
        except experiments.ExperimentError as exc:
            _raise_experiment_error(exc)
    finally:
        connection.close()
    return _ok({"experiment": experiment}, 201)


@studio_api_bp.get("/experiments/<experiment_id>")
def api_experiment_get(experiment_id: str) -> Any:
    connection = _open()
    try:
        experiment = experiments.get_experiment(connection, experiment_id)
    finally:
        connection.close()
    if experiment is None:
        raise _ApiError("not_found", f"no experiment {experiment_id}", 404)
    return _ok({"experiment": experiment})


@studio_api_bp.post("/experiments/<experiment_id>/update")
def api_experiment_update(experiment_id: str) -> Any:
    payload = _validate(ExperimentUpdateRequest, _json_body())
    fields = payload.model_dump(exclude_unset=True)
    connection = _open()
    try:
        try:
            experiment = experiments.update_experiment(
                connection, experiment_id, actor=_phase7_actor(), **fields
            )
        except experiments.ExperimentError as exc:
            _raise_experiment_error(exc)
    finally:
        connection.close()
    return _ok({"experiment": experiment})


@studio_api_bp.post("/experiments/<experiment_id>/delete")
def api_experiment_delete(experiment_id: str) -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = experiments.delete_experiment(
                connection, experiment_id, actor=_phase7_actor()
            )
        except experiments.ExperimentError as exc:
            _raise_experiment_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/performance/compare")
def api_performance_compare() -> Any:
    metric = (request.args.get("metric") or "").strip()
    dimension = (request.args.get("dimension") or "format").strip()
    connection = _open()
    try:
        try:
            result = performance.compare(
                connection,
                metric,
                dimension=dimension,
                platform=(request.args.get("platform") or "").strip(),
                source=(request.args.get("source") or "").strip(),
                day_from=(request.args.get("day_from") or "").strip(),
                day_to=(request.args.get("day_to") or "").strip(),
                minimum_n=_int_query("minimum_n", performance.DEFAULT_MINIMUM_N),
                value_field=(request.args.get("value_field") or "").strip(),
            )
        except performance.PerformanceError as exc:
            _raise_performance_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/performance/overview")
def api_performance_overview() -> Any:
    connection = _open()
    try:
        try:
            data = performance.overview(
                connection,
                metric=(request.args.get("metric") or "").strip(),
                dimension=(request.args.get("dimension") or "format").strip(),
                platform=(request.args.get("platform") or "").strip(),
                source=(request.args.get("source") or "").strip(),
                day_from=(request.args.get("day_from") or "").strip(),
                day_to=(request.args.get("day_to") or "").strip(),
                minimum_n=_int_query("minimum_n", performance.DEFAULT_MINIMUM_N),
            )
        except performance.PerformanceError as exc:
            _raise_performance_error(exc)
    finally:
        connection.close()
    return _ok(data)


# -- Phase 8: autonomous operations (MB8-01..04) -----------------------------


def _phase8_actor() -> str:
    """The signed-in panel session is the single owner these modules are scoped to.

    The panel guard already authenticated the session; the Phase 8 modules (agents, knowledge,
    schedules) refuse any actor other than the literal owner, so the API maps the session to it.
    """
    return "owner"


class NewsroomExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_id: str = Field(default="", max_length=80)
    title: str = Field(default="", max_length=300)
    url: str = Field(default="", max_length=2000)
    publisher: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=4000)
    pillar_slug: str = Field(default="", max_length=120)
    published_at: str = Field(default="", max_length=40)
    max_attempts: int = Field(default=newsroom.DEFAULT_MAX_ATTEMPTS, ge=1, le=10)

    def run_input(self) -> dict[str, Any]:
        fields = (
            "topic_id",
            "title",
            "url",
            "publisher",
            "summary",
            "pillar_slug",
            "published_at",
        )
        return {
            name: getattr(self, name).strip()
            for name in fields
            if getattr(self, name).strip()
        }


class NewsroomRetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False


class AgentToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    reason: str = Field(default="", max_length=300)


class KnowledgeNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default="", max_length=knowledge.MAX_BODY)
    tags: list[str] = Field(default_factory=list, max_length=20)
    campaign_id: str = Field(default="", max_length=80)
    topic_id: str = Field(default="", max_length=80)
    source_ref: str = Field(default="", max_length=300)
    evidence_ref: str = Field(default="", max_length=300)


SCHEDULE_INPUT_FIELDS = (
    "topic_id",
    "title",
    "url",
    "publisher",
    "summary",
    "pillar_slug",
    "published_at",
    "event_date",
    "retrieved_at",
    "content",
)


class ScheduleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["discovery", "research", "production"]
    at_local: str = Field(min_length=1, max_length=5)
    tz: str = Field(default=schedules.DEFAULT_TZ, max_length=80)
    name: str = Field(default="", max_length=120)
    every: Literal["daily"] = "daily"
    enabled: bool = True
    input: dict[str, str] = Field(default_factory=dict)

    @field_validator("input")
    @classmethod
    def _known_input(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted(key for key in value if key not in SCHEDULE_INPUT_FIELDS)
        if unknown:
            raise ValueError("unknown schedule input keys: " + ", ".join(unknown))
        return {key: str(item)[:4000] for key, item in value.items() if str(item).strip()}


class ScheduleToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _raise_newsroom_error(exc: newsroom.NewsroomError) -> None:
    if exc.code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if exc.code == "attempts_exhausted":
        raise _ApiError("attempts_exhausted", str(exc), 409) from None
    raise _ApiError("validation_error", str(exc), 422) from None


def _raise_agent_error(exc: agents.AgentError) -> None:
    code = str(getattr(exc, "code", "") or "invalid_request")
    if code == "unknown_agent":
        raise _ApiError("not_found", str(exc), 404) from None
    if code == "forbidden_actor":
        raise _ApiError("forbidden_actor", str(exc), 403) from None
    if code in ("protected_scope", "unknown_scope"):
        raise _ApiError(code, str(exc), 422) from None
    raise _ApiError("invalid_request", str(exc), 400) from None


def _raise_schedule_error(exc: schedules.ScheduleError) -> None:
    if exc.code == "not_found":
        raise _ApiError("not_found", str(exc), 404) from None
    if exc.code == "forbidden_actor":
        raise _ApiError("forbidden_actor", str(exc), 403) from None
    raise _ApiError("validation_error", str(exc), 422) from None


def _raise_knowledge_error(exc: knowledge.KnowledgeError) -> None:
    if exc.code == "forbidden_actor":
        raise _ApiError("forbidden_actor", str(exc), 403) from None
    if exc.code == "bad_kind":
        raise _ApiError("bad_kind", str(exc), 422) from None
    raise _ApiError("validation_error", str(exc), 422) from None


@studio_api_bp.post("/newsroom/execute")
def api_newsroom_execute() -> Any:
    payload = _validate(NewsroomExecuteRequest, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            result = newsroom.start_newsroom_run(
                connection,
                actor=_phase8_actor(),
                trigger="manual",
                settings=settings,
                input=payload.run_input(),
                max_attempts=payload.max_attempts,
            )
        except newsroom.NewsroomError as exc:
            _raise_newsroom_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.get("/newsroom/runs")
def api_newsroom_runs() -> Any:
    limit = _int_query("limit", 10, low=1, high=100)
    connection = _open()
    try:
        runs = newsroom.list_runs(connection, limit=limit)
    finally:
        connection.close()
    return _ok({"runs": runs, "count": len(runs)})


@studio_api_bp.get("/newsroom/runs/<run_id>")
def api_newsroom_run_get(run_id: str) -> Any:
    connection = _open()
    try:
        run = newsroom.get_run(connection, run_id)
    finally:
        connection.close()
    if run is None:
        raise _ApiError("not_found", f"no workflow run {run_id}", 404)
    return _ok({"run": run})


@studio_api_bp.post("/newsroom/runs/<run_id>/retry")
def api_newsroom_run_retry(run_id: str) -> Any:
    payload = _validate(NewsroomRetryRequest, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            result = newsroom.retry_run(
                connection,
                run_id,
                settings=settings,
                actor=_phase8_actor(),
                force=payload.force,
            )
        except newsroom.NewsroomError as exc:
            _raise_newsroom_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.get("/agents")
def api_agents_list() -> Any:
    connection = _open()
    try:
        rows = agents.list_agents(connection)
    finally:
        connection.close()
    return _ok(
        {
            "agents": rows,
            "count": len(rows),
            "registered": bool(rows),
            "protected_scopes": sorted(agents.PROTECTED_SCOPES),
            "stages": dict(agents.AGENT_FOR_STAGE),
            "message": ""
            if rows
            else "No agents are registered yet; register the nine agents first.",
        }
    )


@studio_api_bp.post("/agents/register")
def api_agents_register() -> Any:
    _json_body()
    connection = _open()
    try:
        before = len(agents.list_agents(connection))
        rows = agents.ensure_agents(connection, actor=_phase8_actor())
    finally:
        connection.close()
    created = len(rows) > before
    return _ok(
        {
            "agents": rows,
            "count": len(rows),
            "registered": True,
            "created": created,
            "message": "Registered the nine agents." if created else "Agents were already registered.",
        },
        201 if created else 200,
    )


@studio_api_bp.post("/agents/<agent>/toggle")
def api_agent_toggle(agent: str) -> Any:
    payload = _validate(AgentToggleRequest, _json_body())
    connection = _open()
    try:
        try:
            updated = agents.set_enabled(
                connection,
                agent,
                payload.enabled,
                actor=_phase8_actor(),
                reason=payload.reason,
            )
        except agents.AgentError as exc:
            _raise_agent_error(exc)
    finally:
        connection.close()
    return _ok({"agent": updated})


@studio_api_bp.get("/knowledge/stats")
def api_knowledge_stats() -> Any:
    connection = _open()
    try:
        try:
            data = knowledge.stats(connection, actor=_phase8_actor())
        except knowledge.KnowledgeError as exc:
            _raise_knowledge_error(exc)
    finally:
        connection.close()
    return _ok(
        {
            **data,
            "kinds": list(knowledge.KINDS),
            "indexed_kinds": list(knowledge.INDEXED_KINDS),
            "routes": dict(knowledge._ROUTE_FOR_KIND),  # noqa: SLF001 - display map
        }
    )


@studio_api_bp.get("/knowledge/search")
def api_knowledge_search() -> Any:
    connection = _open()
    try:
        try:
            data = knowledge.search(
                connection,
                request.args.get("q") or request.args.get("query") or "",
                actor=_phase8_actor(),
                kinds=(request.args.get("kinds") or "").strip() or None,
                campaign_id=(request.args.get("campaign_id") or "").strip(),
                topic_id=(request.args.get("topic_id") or "").strip(),
                limit=_int_query("limit", 20, low=1, high=100),
            )
        except knowledge.KnowledgeError as exc:
            _raise_knowledge_error(exc)
    finally:
        connection.close()
    return _ok(data)


@studio_api_bp.get("/knowledge/entries")
def api_knowledge_entries() -> Any:
    connection = _open()
    try:
        try:
            rows = knowledge.list_entries(
                connection,
                actor=_phase8_actor(),
                kinds=(request.args.get("kind") or request.args.get("kinds") or "").strip() or None,
                campaign_id=(request.args.get("campaign_id") or "").strip(),
                topic_id=(request.args.get("topic_id") or "").strip(),
                limit=_int_query("limit", 50, low=1, high=200),
            )
        except knowledge.KnowledgeError as exc:
            _raise_knowledge_error(exc)
    finally:
        connection.close()
    return _ok({"entries": rows, "count": len(rows)})


@studio_api_bp.post("/knowledge/rebuild")
def api_knowledge_rebuild() -> Any:
    _json_body()
    connection = _open()
    try:
        try:
            result = knowledge.rebuild_index(connection, actor=_phase8_actor())
        except knowledge.KnowledgeError as exc:
            _raise_knowledge_error(exc)
    finally:
        connection.close()
    return _ok(result)


@studio_api_bp.post("/knowledge/entries")
def api_knowledge_entry_create() -> Any:
    payload = _validate(KnowledgeNoteRequest, _json_body())
    connection = _open()
    try:
        try:
            entry = knowledge.upsert_entry(
                connection,
                kind="note",
                title=payload.title,
                body=payload.body,
                tags=payload.tags,
                campaign_id=payload.campaign_id,
                topic_id=payload.topic_id,
                source_ref=payload.source_ref,
                evidence_ref=payload.evidence_ref,
                actor=_phase8_actor(),
            )
        except knowledge.KnowledgeError as exc:
            _raise_knowledge_error(exc)
    finally:
        connection.close()
    return _ok({"entry": entry}, 201)


@studio_api_bp.get("/schedules")
def api_schedules_list() -> Any:
    connection = _open()
    try:
        try:
            rows = schedules.list_schedules(connection, actor=_phase8_actor())
        except schedules.ScheduleError as exc:
            _raise_schedule_error(exc)
    finally:
        connection.close()
    return _ok(
        {
            "schedules": rows,
            "count": len(rows),
            "tasks": list(schedules.TASKS),
            "note": schedules.NO_SILENT_PUBLISH_NOTE,
        }
    )


@studio_api_bp.post("/schedules")
def api_schedule_create() -> Any:
    payload = _validate(ScheduleCreateRequest, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            result = schedules.create_schedule(
                connection,
                task=payload.task,
                at_local=payload.at_local,
                tz=payload.tz,
                name=payload.name,
                input=payload.input,
                every=payload.every,
                enabled=payload.enabled,
                actor=_phase8_actor(),
                settings=settings,
            )
        except schedules.ScheduleError as exc:
            _raise_schedule_error(exc)
    finally:
        connection.close()
    return _ok(result, 201 if result.get("created") else 200)


@studio_api_bp.post("/schedules/<schedule_id>/toggle")
def api_schedule_toggle(schedule_id: str) -> Any:
    payload = _validate(ScheduleToggleRequest, _json_body())
    settings = _settings()
    connection = _open()
    try:
        try:
            schedule = schedules.set_enabled(
                connection,
                schedule_id,
                enabled=payload.enabled,
                actor=_phase8_actor(),
                settings=settings,
            )
        except schedules.ScheduleError as exc:
            _raise_schedule_error(exc)
    finally:
        connection.close()
    return _ok({"schedule": schedule})


@studio_api_bp.post("/schedules/due")
def api_schedules_due() -> Any:
    _json_body()
    settings = _settings()
    connection = _open()
    try:
        result = schedules.run_due_schedules(connection, settings=settings)
    finally:
        connection.close()
    return _ok(result)
