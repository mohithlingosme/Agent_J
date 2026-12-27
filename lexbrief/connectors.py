"""Distribution connectors for the six social channels and the website (spec §11, §18; R8).

This module adds the R8 connector layer on top of the existing distribution code:

* the §11.2 **connector configuration record** (``channel_connectors``): channel, account
  identity, provider, API version, docs link and retrieval date, permission scopes,
  connected status, credential reference (the *name* of a vault secret — never the raw
  secret), last health check, publisher enablement, cost model and fallback mode;
* the FR-051 **single-publisher rule**: exactly one active publisher per channel. A
  second provider on the same channel is rejected with ``code="channel_conflict"`` and
  a partial unique index in schema v16 refuses it at the database level too. A switch
  disables the old publisher and enables the new one in one audited call;
* the §18.2 **connector contract** implemented by deterministic, offline mock
  connectors for Instagram, Facebook Page, LinkedIn personal, YouTube, X, Threads and
  the website. Capabilities a connector cannot support return an explicit
  ``{"ok": False, "status": "unsupported", ...}`` answer — never a fake success;
* per-connector **rate-limit holds** (HTTP 429 with ``retry_after``) and **credential
  revocation** (HTTP 401) handling used by the Studio dispatcher (FR-058).

Every adapter in this build is a mock: a connector answers its health check and accepts
its payload locally, and ``live_verified`` stays ``0`` unless an owner-authorised live
test is recorded with an approval reference (:func:`record_live_verification`). No
network call is made anywhere in this module. Provider names, API versions, docs links
and permission scopes are recorded from the Phase 0 API research and the legacy
``lexbrief.distribute`` layer; they have not been exercised against a live developer
app. Re-confirm the current API version and scope names against the official docs
before OAuth registration.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "ConnectorError",
    "CONNECTOR_CHANNELS",
    "CONNECTOR_STATUSES",
    "STATUS_LABELS",
    "COST_MODELS",
    "FALLBACK_MODES",
    "SCHEDULER_PROVIDERS",
    "DOCS_RETRIEVED_AT",
    "CATALOG_NOTE",
    "PROVIDER_CATALOG",
    "ChannelMockAdapter",
    "register_adapter",
    "reset_adapters",
    "get_adapter",
    "install_mock_adapters",
    "get_connector",
    "list_connectors",
    "active_publisher",
    "health_history",
    "evaluate_connector",
    "register_connector",
    "health_check",
    "enable_publisher",
    "disable_publisher",
    "switch_publisher",
    "revoke_connector",
    "reconnect_connector",
    "record_rate_limit",
    "clear_rate_limit",
    "record_live_verification",
    "dispatch_gate",
    "connector_matrix",
]

#: §11.1 destinations.
CONNECTOR_CHANNELS: tuple[str, ...] = (
    "instagram",
    "facebook",
    "linkedin",
    "youtube",
    "x",
    "threads",
    "website",
)

CONNECTOR_STATUSES: tuple[str, ...] = (
    "not_configured",
    "connected",
    "permission_missing",
    "publishing_unavailable",
    "error",
    "disabled",
)

STATUS_LABELS: dict[str, str] = {
    "not_configured": "Not configured",
    "connected": "Connected (mock adapter)",
    "permission_missing": "Permission missing",
    "publishing_unavailable": "Publishing unavailable",
    "error": "Error",
    "disabled": "Disabled",
}

COST_MODELS: tuple[str, ...] = ("free", "official_quota", "metered", "unknown")
FALLBACK_MODES: tuple[str, ...] = ("manual_package", "queue", "none")

#: Approved third-party schedulers a channel may use instead of its direct adapter
#: (§11.2). Their credential is the scheduler's own API key, so they carry no platform
#: OAuth scopes in this table.
SCHEDULER_PROVIDERS: tuple[str, ...] = ("buffer",)

#: Date the Phase 0 API research read the vendor documentation that the catalog records.
DOCS_RETRIEVED_AT = "2026-12-13"

CATALOG_NOTE = (
    "Provider names, API versions, docs links and permission scopes are recorded from the "
    "Phase 0 API research and the legacy distribute layer; they have not been exercised "
    "against a live developer app. Re-confirm the current API version and scope names "
    "against the official docs before an OAuth app is registered. Every adapter in this "
    "build is a mock: nothing here contacts a platform."
)

#: Per-channel recorded provider facts. ``api_version`` is the version recorded in the
#: repository where one exists (Instagram Graph v27.0 from distribute/instagram.py,
#: YouTube Data API v3, X API v2) and the literal ``unrecorded`` otherwise — an honest
#: marker that the exact version must be confirmed before live use, not an invented one.
PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "instagram": {
        "label": "Instagram Creator",
        "provider": "instagram-graph",
        "api_version": "v27.0",
        "docs_url": "https://developers.facebook.com/documentation/instagram-platform/content-publishing",
        "required_scopes": ("instagram_basic", "instagram_content_publish"),
        "optional_scopes": ("pages_show_list",),
        "cost_model": "free",
        "fallback_mode": "manual_package",
        "text_limit": 2200,
        "requires_media": True,
    },
    "facebook": {
        "label": "Facebook Page",
        "provider": "meta-graph-pages",
        "api_version": "unrecorded",
        "docs_url": "https://developers.facebook.com/docs/pages-api/posts",
        "required_scopes": ("pages_manage_posts", "pages_read_engagement"),
        "optional_scopes": (),
        "cost_model": "free",
        "fallback_mode": "manual_package",
        "text_limit": 63206,
        "requires_media": False,
    },
    "linkedin": {
        "label": "LinkedIn personal",
        "provider": "linkedin-posts-api",
        "api_version": "unrecorded",
        "docs_url": "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api",
        "required_scopes": ("w_member_social",),
        "optional_scopes": ("openid", "profile"),
        "cost_model": "free",
        "fallback_mode": "manual_package",
        "text_limit": 3000,
        "requires_media": False,
    },
    "youtube": {
        "label": "YouTube",
        "provider": "youtube-upload",
        "api_version": "v3",
        "docs_url": "https://developers.google.com/youtube/v3/docs/videos/insert",
        "required_scopes": ("https://www.googleapis.com/auth/youtube.upload",),
        "optional_scopes": ("https://www.googleapis.com/auth/youtube.readonly",),
        "cost_model": "official_quota",
        "fallback_mode": "manual_package",
        "text_limit": 100,
        "requires_media": True,
    },
    "x": {
        "label": "X",
        "provider": "x-api-v2",
        "api_version": "v2",
        "docs_url": "https://docs.x.com/x-api/posts/creation",
        "required_scopes": ("tweet.read", "tweet.write", "users.read"),
        "optional_scopes": (),
        "cost_model": "metered",
        "fallback_mode": "manual_package",
        "text_limit": 280,
        "requires_media": False,
    },
    "threads": {
        "label": "Threads",
        "provider": "threads-api",
        "api_version": "unrecorded",
        "docs_url": "https://developers.facebook.com/docs/threads/posts",
        "required_scopes": ("threads_basic", "threads_content_publish"),
        "optional_scopes": (),
        "cost_model": "free",
        "fallback_mode": "manual_package",
        "text_limit": 500,
        "requires_media": False,
    },
    "website": {
        "label": "MohithBrief website",
        "provider": "website-static-deploy",
        "api_version": "unrecorded",
        "docs_url": "https://developers.cloudflare.com/pages/",
        "required_scopes": (),
        "optional_scopes": (),
        "cost_model": "free",
        "fallback_mode": "manual_package",
        "text_limit": 200000,
        "requires_media": False,
    },
}

_SECRET_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")


class ConnectorError(ValueError):
    """A refused connector operation. ``code`` is a stable machine-readable reason."""

    def __init__(self, message: str, *, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.code = code


def _clean(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _json_text(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _json_load(raw: Any, default: Any) -> Any:
    if raw in (None, ""):
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        loaded = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return loaded if isinstance(loaded, type(default)) else default


def _channel(value: Any) -> str:
    name = _clean(value, 40).lower()
    if name not in CONNECTOR_CHANNELS:
        raise ConnectorError(
            f"channel must be one of {', '.join(CONNECTOR_CHANNELS)}, not {name or '(empty)'!r}",
            code="validation",
        )
    return name


def _now(now: Any = "") -> str:
    text = str(now or "").strip()
    if not text:
        return utc_now()
    return text


def _moment(text: str) -> datetime | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _stamp(now: Any = "") -> str:
    """Normalise a clock argument to an aware UTC ISO-8601 string."""
    text = _now(now)
    moment = _moment(text)
    if moment is not None:
        return moment.isoformat(timespec="seconds")
    return utc_now()


# -- mock connector adapters (the §18.2 contract) ----------------------------


class ChannelMockAdapter:
    """Deterministic test double implementing the §18.2 connector contract (R8).

    ``outcome`` selects what :meth:`publish` does: ``accepted``,
    ``timeout_after_accept``, ``timeout_lost``, ``server_error_after_accept``,
    ``server_error``, ``rejected``, ``rejected_no_id``, ``rate_limited`` (429 with
    ``retry_after`` seconds) or ``token_revoked`` (401). :meth:`check` is the status
    lookup the dispatcher uses to reconcile. No network call is made.
    """

    platform = ""

    def __init__(
        self,
        channel: str,
        *,
        outcome: str = "accepted",
        retry_after: int = 60,
        check_error: str = "",
        probe_error: str = "",
        url_base: str = "https://mock.example.test/",
    ) -> None:
        name = _channel(channel)
        self.channel = name
        self.platform = name
        self.outcome = outcome
        self.retry_after = int(retry_after)
        self.check_error = probe_error and "" or check_error
        self.probe_error = probe_error
        self.url_base = url_base.rstrip("/") + "/"
        self.sent: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.posts: dict[str, dict[str, str]] = {}
        self.calls: dict[str, int] = {}

    # -- contract helpers ---------------------------------------------------

    def _count(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    def get_capabilities(self) -> dict[str, Any]:
        self._count("get_capabilities")
        spec = PROVIDER_CATALOG[self.channel]
        return {
            "channel": self.channel,
            "label": spec["label"],
            "provider": spec["provider"],
            "api_version": spec["api_version"],
            "docs_url": spec["docs_url"],
            "required_scopes": list(spec["required_scopes"]),
            "optional_scopes": list(spec["optional_scopes"]),
            "text_limit": spec["text_limit"],
            "requires_media": spec["requires_media"],
            "supports_scheduling": True,
            "supports_metrics": False,
            "mock": True,
            "live_verified": False,
            "cost_model": spec["cost_model"],
        }

    def health_check(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("health_check")
        if self.probe_error:
            return {"ok": False, "status": "error", "error": self.probe_error}
        return {
            "ok": True,
            "status": "connected",
            "detail": f"{self.channel} mock connector answered its health check",
            "mock": True,
            "live_verified": False,
        }

    # The Studio capability evaluation calls ``probe`` when an adapter exposes it.
    def probe(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.health_check(account)

    def connect(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("connect")
        return {
            "ok": True,
            "status": "connected",
            "mock": True,
            "live_verified": False,
            "detail": (
                "mock connector: no OAuth exchange is performed; a live connection needs "
                "the owner to authorise the account first"
            ),
        }

    def authorise(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("authorise")
        return self.connect(account)

    def refresh_credentials(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("refresh_credentials")
        return {
            "ok": False,
            "status": "unsupported",
            "reason": "a mock connector holds no credential to refresh",
        }

    def prepare_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        self._count("prepare_payload")
        data = dict(item or {})
        text = ""
        for field in ("text", "body", "lead", "headline", "title"):
            candidate = _clean(data.get(field), 100000)
            if candidate:
                text = candidate
                break
        payload: dict[str, Any] = {
            "channel": self.channel,
            "title": _clean(data.get("title") or data.get("headline"), 1000),
            "text": text,
            "media": list(data.get("media") or []),
            "idempotency_key": _clean(data.get("idempotency_key"), 120),
            "disclosures": list(data.get("disclosures") or []),
        }
        return payload

    def validate_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._count("validate_payload")
        data = dict(payload or {})
        spec = PROVIDER_CATALOG[self.channel]
        candidate = _clean(data.get("title"), 100000) if self.channel == "youtube" else ""
        if not candidate:
            candidate = _clean(data.get("text"), 100000)
        errors: list[str] = []
        if not candidate:
            errors.append("the payload has no text")
        if len(candidate) > int(spec["text_limit"]):
            errors.append(
                f"text is {len(candidate)} characters; the {self.channel} limit recorded in "
                f"the catalog is {spec['text_limit']}"
            )
        if spec["requires_media"] and not data.get("media"):
            errors.append(f"{self.channel} requires at least one media item")
        return {
            "valid": not errors,
            "errors": errors,
            "limit": int(spec["text_limit"]),
            "length": len(candidate),
        }

    def _store(self, payload: dict[str, Any]) -> dict[str, str]:
        key = str(payload.get("idempotency_key") or "")
        post = self.posts.get(key)
        if post is None:
            external_id = deterministic_id(self.channel, key)
            post = {"external_id": external_id, "url": f"{self.url_base}{external_id}"}
            self.posts[key] = post
        return post

    def publish(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._count("publish")
        self.sent.append(dict(payload))
        outcome = self.outcome
        if outcome == "accepted":
            post = self._store(payload)
            return {"outcome": "accepted", **post}
        if outcome == "timeout_after_accept":
            self._store(payload)
            return {"outcome": "timeout", "detail": f"{self.channel} mock timed out after accepting"}
        if outcome == "timeout_lost":
            return {"outcome": "timeout", "detail": f"{self.channel} mock timed out and stored nothing"}
        if outcome == "server_error_after_accept":
            self._store(payload)
            return {"outcome": "server_error", "detail": f"{self.channel} mock answered 503 after accepting"}
        if outcome == "server_error":
            return {"outcome": "server_error", "detail": f"{self.channel} mock answered 503 and stored nothing"}
        if outcome == "rejected":
            return {"outcome": "rejected", "detail": f"{self.channel} mock refused the post: validation failed"}
        if outcome == "rejected_no_id":
            return {"outcome": "accepted", "external_id": "", "url": ""}
        if outcome == "rate_limited":
            return {
                "outcome": "rate_limited",
                "retry_after": self.retry_after,
                "status_code": 429,
                "detail": (
                    f"{self.channel} mock answered 429 with retry-after {self.retry_after} seconds"
                ),
            }
        if outcome == "token_revoked":
            return {
                "outcome": "token_revoked",
                "status_code": 401,
                "detail": f"{self.channel} mock answered 401: the access token was revoked",
            }
        return {"outcome": "rejected", "detail": f"{self.channel} mock has no outcome named {outcome!r}"}

    def publish_or_dispatch(
        self, payload: dict[str, Any], idempotency_key: str = ""
    ) -> dict[str, Any]:
        merged = dict(payload or {})
        if idempotency_key:
            merged["idempotency_key"] = idempotency_key
        return self.publish(merged)

    def check(
        self,
        *,
        idempotency_key: str = "",
        external_id: str = "",
        **_: Any,
    ) -> dict[str, Any]:
        self._count("check")
        self.checks.append(
            {"idempotency_key": str(idempotency_key or ""), "external_id": str(external_id or "")}
        )
        if self.check_error:
            return {"found": False, "error": self.check_error}
        if idempotency_key and idempotency_key in self.posts:
            return {"found": True, **self.posts[idempotency_key], "state": "published"}
        if external_id:
            for post in self.posts.values():
                if post["external_id"] == external_id:
                    return {"found": True, **post, "state": "published"}
        return {"found": False}

    def get_remote_status(
        self, remote_id: str = "", *, idempotency_key: str = ""
    ) -> dict[str, Any]:
        self._count("get_remote_status")
        return self.check(idempotency_key=idempotency_key, external_id=remote_id)

    def get_metrics(self, remote_id: str = "", period: str = "") -> dict[str, Any]:
        self._count("get_metrics")
        return {
            "ok": False,
            "status": "unsupported",
            "reason": "the mock connector does not report metrics; no number is invented",
        }

    def revoke(self) -> dict[str, Any]:
        self._count("revoke")
        return {
            "ok": True,
            "revoked": True,
            "mock": True,
            "detail": "the mock connector is disconnected; the caller records the revocation",
        }

    def disconnect(self) -> dict[str, Any]:
        self._count("disconnect")
        return self.revoke()

    def estimate_cost(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("estimate_cost")
        model = PROVIDER_CATALOG[self.channel]["cost_model"]
        if model == "metered":
            return {
                "currency": "INR",
                "amount": None,
                "cost_model": model,
                "detail": (
                    "the platform is metered per use; this build does not estimate the charge "
                    "and the owner approval and budget gate apply before any paid call"
                ),
            }
        return {
            "currency": "INR",
            "amount": 0.0,
            "cost_model": model,
            "detail": "no per-call charge is recorded for this channel",
        }

    def record_cost(self, response: dict[str, Any] | None = None) -> dict[str, Any]:
        self._count("record_cost")
        amount = 0.0
        if isinstance(response, dict) and response.get("amount_inr") not in (None, ""):
            try:
                amount = float(response.get("amount_inr"))
            except (TypeError, ValueError):
                amount = 0.0
        if amount != 0.0:
            raise ConnectorError(
                "a non-zero platform charge cannot be recorded from a mock connector; the "
                "zero-cost policy and the ledger CHECK refuse a publish that costs money "
                "without an owner-approved paid capability",
                code="paid_capability_blocked",
            )
        return {
            "recorded": False,
            "amount_inr": 0.0,
            "detail": "the mock connector charges nothing; there is no ledger row to write",
        }


#: Process-local connector adapter registry: one mock connector per channel.
_ADAPTERS: dict[str, Any] = {
    channel: ChannelMockAdapter(channel) for channel in CONNECTOR_CHANNELS
}


def register_adapter(channel: str, adapter: Any) -> None:
    """Register the adapter a connector health check on ``channel`` will use."""
    name = _channel(channel)
    if adapter is None:
        _ADAPTERS.pop(name, None)
        return
    _ADAPTERS[name] = adapter


def reset_adapters() -> None:
    """Back to the default registry: one fresh mock connector per channel."""
    _ADAPTERS.clear()
    for channel in CONNECTOR_CHANNELS:
        _ADAPTERS[channel] = ChannelMockAdapter(channel)


def get_adapter(channel: str) -> Any | None:
    """The connector adapter for ``channel``, or None when this build has none."""
    return _ADAPTERS.get(str(channel or "").strip().lower())


def install_mock_adapters() -> list[str]:
    """Register every channel's mock connector in the Studio publishing registry.

    Explicit opt-in for end-to-end dispatch tests and the R8 evaluation. The default
    Studio registry is left untouched (only ``mock``) so an unconfigured real channel
    keeps reporting ``publishing_unavailable`` there.
    """
    from lexbrief.studio import publishing

    registered: list[str] = []
    for channel in CONNECTOR_CHANNELS:
        adapter = get_adapter(channel)
        if adapter is not None:
            publishing.register_adapter(channel, adapter)
            registered.append(channel)
    return registered


# -- connector rows ----------------------------------------------------------


def _row(conn: sqlite3.Connection, connector_id: str) -> Any:
    return conn.execute(
        "SELECT * FROM channel_connectors WHERE connector_id = ?", (str(connector_id),)
    ).fetchone()


def _connector_dict(row: Any) -> dict[str, Any]:
    channel = str(row["channel"])
    spec = PROVIDER_CATALOG.get(channel, {})
    scopes = [str(s) for s in _json_load(row["permission_scopes_json"], [])]
    required = [str(s) for s in (spec.get("required_scopes") or ())]
    status = str(row["connected_status"] or "not_configured")
    return {
        "connector_id": str(row["connector_id"]),
        "channel": channel,
        "label": str(spec.get("label") or channel),
        "provider": str(row["provider"]),
        "provider_label": str(row["provider_label"] or ""),
        "api_version": str(row["api_version"] or ""),
        "docs_url": str(row["docs_url"] or ""),
        "docs_retrieved_at": str(row["docs_retrieved_at"] or ""),
        "account_identity": str(row["account_identity"] or ""),
        "account_id": str(row["account_id"] or ""),
        "permission_scopes": scopes,
        "granted_scopes": list(scopes),
        "required_scopes": required,
        "missing_scopes": [s for s in required if s not in scopes],
        "connected_status": status,
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "credential_ref": str(row["credential_ref"] or ""),
        "last_health_check_at": str(row["last_health_check_at"] or ""),
        "last_health_detail": str(row["last_health_detail"] or ""),
        "publisher_enabled": bool(int(row["publisher_enabled"] or 0)),
        "cost_model": str(row["cost_model"] or "unknown"),
        "fallback_mode": str(row["fallback_mode"] or "manual_package"),
        "live_verified": bool(int(row["live_verified"] or 0)),
        "live_verification_ref": str(row["live_verification_ref"] or ""),
        "revoked_at": str(row["revoked_at"] or ""),
        "rate_limited_until": str(row["rate_limited_until"] or ""),
        "rate_limit_detail": str(row["rate_limit_detail"] or ""),
        "detail": _json_load(row["detail_json"], {}),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_connector(conn: sqlite3.Connection, connector_id: str) -> dict[str, Any] | None:
    row = _row(conn, connector_id)
    return _connector_dict(row) if row is not None else None


def list_connectors(conn: sqlite3.Connection, channel: str = "") -> list[dict[str, Any]]:
    if channel:
        name = _channel(channel)
        rows = conn.execute(
            "SELECT * FROM channel_connectors WHERE channel = ? ORDER BY created_at, connector_id",
            (name,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM channel_connectors ORDER BY channel, created_at, connector_id"
        ).fetchall()
    return [_connector_dict(row) for row in rows]


def active_publisher(conn: sqlite3.Connection, channel: str) -> dict[str, Any] | None:
    """The single enabled publisher connector for ``channel``, or None."""
    name = _channel(channel)
    row = conn.execute(
        "SELECT * FROM channel_connectors WHERE channel = ? AND publisher_enabled = 1",
        (name,),
    ).fetchone()
    return _connector_dict(row) if row is not None else None


def health_history(conn: sqlite3.Connection, connector_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM connector_health_checks WHERE connector_id = ?"
        " ORDER BY check_id DESC LIMIT ?",
        (str(connector_id), max(1, min(int(limit or 50), 200))),
    ).fetchall()
    return [
        {
            "check_id": int(row["check_id"]),
            "connector_id": str(row["connector_id"]),
            "checked_at": str(row["checked_at"]),
            "status": str(row["status"]),
            "detail": str(row["detail"] or ""),
            "detail_json": _json_load(row["detail_json"], {}),
        }
        for row in rows
    ]


# -- status evaluation -------------------------------------------------------


def evaluate_connector(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    adapter: Any = None,
    probe: bool = True,
) -> dict[str, Any]:
    """One connector's capability, computed from the rows that exist.

    Never invents ``connected``: the status is ``connected`` only when the credential
    reference is active in the vault, every required scope is granted, an adapter is
    registered and its health check answered ok. A revoked connector is ``disabled``.
    """
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    info = _connector_dict(row)
    spec = PROVIDER_CATALOG[info["channel"]]
    info.update(
        {
            "reasons": [],
            "adapter_implemented": False,
            "adapter_kind": "",
            "checked_at": _now(),
        }
    )

    def settle(status: str, *reasons: str) -> dict[str, Any]:
        info["status"] = status
        info["connected_status"] = status
        info["status_label"] = STATUS_LABELS.get(status, status)
        info["reasons"] = [reason for reason in reasons if reason]
        return info

    if info["revoked_at"]:
        return settle(
            "disabled",
            f"the connector credential was revoked at {info['revoked_at']}; reconnect it first",
        )
    if info["provider"] in SCHEDULER_PROVIDERS:
        resolved = adapter if adapter is not None else get_adapter(info["channel"])
        if resolved is None:
            return settle(
                "publishing_unavailable",
                f"no scheduler adapter is implemented for {info['provider']} in this build",
            )
        info["adapter_implemented"] = True
        info["adapter_kind"] = "scheduler"
    else:
        ref = info["credential_ref"]
        if not ref:
            return settle(
                "not_configured",
                "no credential reference is attached; store the token in the vault and "
                "reference its name",
            )
        secret = conn.execute(
            "SELECT status FROM secret_refs WHERE name = ?", (ref,)
        ).fetchone()
        if secret is None:
            return settle(
                "not_configured",
                f"the credential reference {ref!r} is not in the vault",
            )
        secret_state = str(secret["status"] or "")
        if secret_state != "active":
            return settle(
                "not_configured",
                f"the credential reference {ref!r} is {secret_state or 'inactive'}; "
                "re-store or rotate it",
            )
        if info["missing_scopes"]:
            return settle(
                "permission_missing",
                "the connector grant lacks required scope(s): "
                + ", ".join(info["missing_scopes"]),
            )
        resolved = adapter if adapter is not None else get_adapter(info["channel"])
        if resolved is None:
            return settle(
                "publishing_unavailable",
                f"no connector adapter is implemented for {spec['label']} in this build; "
                "the manual fallback is available",
            )
        info["adapter_implemented"] = True
        info["adapter_kind"] = "mock" if isinstance(resolved, ChannelMockAdapter) else "custom"

    if not probe:
        # Without a probe the stored status stands; registration never claims connected.
        stored = str(row["connected_status"] or "not_configured")
        if stored == "connected":
            return settle(
                "error",
                "the stored status is connected but no probe ran in this call; run a health check",
            )
        return settle(stored if stored in CONNECTOR_STATUSES else "not_configured")

    check_fn = getattr(resolved, "health_check", None) or getattr(resolved, "probe", None)
    if callable(check_fn):
        try:
            answer = check_fn(
                {
                    "connector_id": info["connector_id"],
                    "channel": info["channel"],
                    "scopes": list(info["permission_scopes"]),
                }
            )
        except Exception as exc:  # noqa: BLE001 - a failed probe is an honest Error state
            return settle("error", f"the connector health check failed: {type(exc).__name__}: {exc}")
        if isinstance(answer, dict) and answer.get("ok") is False:
            return settle(
                "error",
                str(answer.get("error") or "the connector health check reported a failure"),
            )
    return settle(
        "connected",
        f"the connector credential is active, every required scope is granted and the "
        f"{info['adapter_kind'] or 'registered'} adapter answered its health check",
    )


def _validate_scopes(channel: str, provider: str, scopes: Any) -> list[str]:
    spec = PROVIDER_CATALOG[channel]
    if scopes is None:
        return []
    if not isinstance(scopes, list):
        raise ConnectorError("permission_scopes must be a list of strings", code="validation")
    clean: list[str] = []
    if provider in SCHEDULER_PROVIDERS:
        if any(_clean(item, 200) for item in scopes):
            raise ConnectorError(
                f"{provider} is a third-party scheduler: its credential is the scheduler's own "
                "API key, so no platform OAuth scope is recorded on this connector",
                code="scope_not_official",
            )
        return []
    allowed = set(spec["required_scopes"]) | set(spec["optional_scopes"])
    for item in scopes:
        scope = _clean(item, 200)
        if not scope:
            continue
        if scope not in allowed:
            raise ConnectorError(
                f"scope {scope!r} is not an official {channel} permission recorded in the "
                f"catalog (official: {', '.join(sorted(allowed)) or 'none'})",
                code="scope_not_official",
            )
        if scope not in clean:
            clean.append(scope)
    if len(clean) > 50:
        raise ConnectorError("permission_scopes accepts at most 50 entries", code="validation")
    return clean


def _active_other(conn: sqlite3.Connection, channel: str, connector_id: str) -> Any:
    return conn.execute(
        "SELECT * FROM channel_connectors WHERE channel = ? AND publisher_enabled = 1"
        " AND connector_id <> ?",
        (channel, str(connector_id)),
    ).fetchone()


def _conflict(channel: str, other: Any) -> ConnectorError:
    label = f"{other['provider']} ({other['connector_id']})" if other is not None else "another provider"
    return ConnectorError(
        f"{channel} already has an active publisher: {label}. Exactly one active publisher is "
        "allowed per channel (FR-051); disable it or use switch_publisher, never both.",
        code="channel_conflict",
    )


def register_connector(
    conn: sqlite3.Connection,
    *,
    channel: str,
    account_identity: str,
    provider: str = "",
    api_version: str = "",
    account_id: str = "",
    credential_ref: str = "",
    permission_scopes: Any = None,
    cost_model: str = "",
    fallback_mode: str = "",
    detail: dict[str, Any] | None = None,
    publisher_enabled: bool | None = None,
    adapter: Any = None,
    probe: bool = True,
    actor: str = "owner",
    now: Any = "",
) -> dict[str, Any]:
    """Create or update the connector configuration for one channel + provider.

    Registration records facts only: a connector is never marked ``connected`` without
    its adapter answering the health check (``probe=True``). Setting
    ``publisher_enabled=True`` when another connector of the same channel is already
    the active publisher raises ``ConnectorError(code="channel_conflict")`` (FR-051).
    """
    name = _channel(channel)
    spec = PROVIDER_CATALOG[name]
    who = _clean(actor, 60) or "owner"
    stamp = _stamp(now)

    chosen_provider = _clean(provider, 80).lower() or spec["provider"]
    if chosen_provider != spec["provider"] and chosen_provider not in SCHEDULER_PROVIDERS:
        raise ConnectorError(
            f"provider {chosen_provider!r} is not a recorded provider for {name}; the direct "
            f"provider is {spec['provider']!r} and third-party schedulers are "
            f"{', '.join(SCHEDULER_PROVIDERS)}",
            code="unknown_provider",
        )
    direct = chosen_provider == spec["provider"]
    version = _clean(api_version, 40) or (
        spec["api_version"] if direct else "third-party-scheduler"
    )
    identity = _clean(account_identity, 160)
    if not identity:
        raise ConnectorError("a connector needs an account identity (the account it posts as)", code="validation")

    linked_account = _clean(account_id, 80)
    if linked_account and conn.execute(
        "SELECT 1 FROM social_accounts WHERE account_id = ?", (linked_account,)
    ).fetchone() is None:
        raise ConnectorError(
            f"no social account {linked_account!r} is registered; register the account first",
            code="validation",
        )

    ref = _clean(credential_ref, 80)
    if ref:
        if not _SECRET_NAME_RE.match(ref):
            raise ConnectorError(
                "credential_ref must be the name of a vault secret (for example "
                "'linkedin_token'), never the secret value itself",
                code="validation",
            )
        if conn.execute("SELECT 1 FROM secret_refs WHERE name = ?", (ref,)).fetchone() is None:
            raise ConnectorError(
                f"no secret named {ref!r} exists in the vault; store it first or leave "
                "credential_ref blank",
                code="validation",
            )

    scopes = _validate_scopes(name, chosen_provider, permission_scopes)

    model = _clean(cost_model, 20).lower() or (spec["cost_model"] if direct else "unknown")
    if model not in COST_MODELS:
        raise ConnectorError(
            f"cost_model must be one of {', '.join(COST_MODELS)}, not {model!r}", code="validation"
        )
    fallback = _clean(fallback_mode, 20).lower() or spec["fallback_mode"]
    if fallback not in FALLBACK_MODES:
        raise ConnectorError(
            f"fallback_mode must be one of {', '.join(FALLBACK_MODES)}, not {fallback!r}",
            code="validation",
        )
    clean_detail: dict[str, Any] = {}
    if detail is not None:
        if not isinstance(detail, dict):
            raise ConnectorError("detail must be an object", code="validation")
        clean_detail = dict(detail)

    connector_id = deterministic_id("con", name, chosen_provider)
    existing = _row(conn, connector_id)
    want_enabled: bool | None = publisher_enabled
    if want_enabled is True:
        other = _active_other(conn, name, connector_id)
        if other is not None:
            raise _conflict(name, other)
    if existing is not None:
        previous = _json_load(existing["detail_json"], {})
        merged_detail = dict(previous)
        merged_detail.update(clean_detail)
        was_enabled = bool(int(existing["publisher_enabled"] or 0))
        enable_now = was_enabled if want_enabled is None else bool(want_enabled)
        revoked_at = str(existing["revoked_at"] or "")
        previous_ref = str(existing["credential_ref"] or "")
        if revoked_at and ref and ref != previous_ref:
            revoked_at = ""  # a fresh credential reference reconnects the connector
        conn.execute(
            """
            UPDATE channel_connectors SET
                provider_label = ?, api_version = ?, docs_url = ?, docs_retrieved_at = ?,
                account_identity = ?, account_id = ?, permission_scopes_json = ?,
                credential_ref = ?, cost_model = ?, fallback_mode = ?, publisher_enabled = ?,
                revoked_at = ?, detail_json = ?, updated_at = ?
            WHERE connector_id = ?
            """,
            (
                spec["label"],
                version,
                spec["docs_url"],
                DOCS_RETRIEVED_AT,
                identity,
                linked_account,
                _json_text(scopes),
                ref,
                model,
                fallback,
                1 if enable_now else 0,
                revoked_at,
                _json_text(merged_detail),
                stamp,
                connector_id,
            ),
        )
    else:
        enable_now = bool(want_enabled)
        conn.execute(
            """
            INSERT INTO channel_connectors (
                connector_id, channel, provider, provider_label, api_version, docs_url,
                docs_retrieved_at, account_identity, account_id, permission_scopes_json,
                connected_status, credential_ref, last_health_check_at, last_health_detail,
                publisher_enabled, cost_model, fallback_mode, live_verified,
                live_verification_ref, revoked_at, rate_limited_until, rate_limit_detail,
                detail_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'not_configured', ?, '', '', ?, ?, ?, 0,
                      '', '', '', '', ?, ?, ?)
            """,
            (
                connector_id,
                name,
                chosen_provider,
                spec["label"],
                version,
                spec["docs_url"],
                DOCS_RETRIEVED_AT,
                identity,
                linked_account,
                _json_text(scopes),
                ref,
                1 if enable_now else 0,
                model,
                fallback,
                _json_text(clean_detail),
                stamp,
                stamp,
            ),
        )
    audit.record(
        conn,
        "connector.registered" if existing is None else "connector.updated",
        actor=who,
        entity_type="channel_connector",
        entity_id=connector_id,
        detail={
            "channel": name,
            "provider": chosen_provider,
            "api_version": version,
            "credential_ref": ref,
            "permission_scopes": scopes,
            "publisher_enabled": enable_now,
        },
    )
    health = None
    if probe:
        health = health_check(conn, connector_id, adapter=adapter, actor=who, now=stamp)
    return {
        "created": existing is None,
        "connector": get_connector(conn, connector_id) or {},
        "health": health,
    }


def health_check(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    adapter: Any = None,
    actor: str = "system",
    now: Any = "",
) -> dict[str, Any]:
    """Probe the connector's adapter and store the outcome as a new health-check row."""
    stamp = _stamp(now)
    who = _clean(actor, 60) or "system"
    evaluated = evaluate_connector(conn, connector_id, adapter=adapter, probe=True)
    detail_text = "; ".join(evaluated["reasons"])
    conn.execute(
        "UPDATE channel_connectors SET connected_status = ?, last_health_check_at = ?,"
        " last_health_detail = ?, updated_at = ? WHERE connector_id = ?",
        (
            evaluated["status"],
            stamp,
            detail_text[:400],
            stamp,
            str(connector_id),
        ),
    )
    conn.execute(
        "INSERT INTO connector_health_checks (connector_id, checked_at, status, detail, detail_json)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            str(connector_id),
            stamp,
            evaluated["status"],
            detail_text[:400],
            _json_text(
                {
                    "reasons": evaluated["reasons"],
                    "adapter_kind": evaluated["adapter_kind"],
                    "mock": evaluated["adapter_kind"] == "mock",
                    "live_verified": evaluated["live_verified"],
                }
            ),
        ),
    )
    audit.record(
        conn,
        "connector.health.checked",
        actor=who,
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={
            "channel": evaluated["channel"],
            "provider": evaluated["provider"],
            "status": evaluated["status"],
            "reasons": evaluated["reasons"],
        },
    )
    evaluated["checked_at"] = stamp
    evaluated["last_health_check_at"] = stamp
    evaluated["last_health_detail"] = detail_text[:400]
    return evaluated


# -- publisher enablement (FR-051) -------------------------------------------


def _require_actor(actor: str, what: str) -> str:
    who = _clean(actor, 60)
    if not who:
        raise ConnectorError(f"{what} needs an actor", code="missing_actor")
    return who


def enable_publisher(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    actor: str,
    reason: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Make ``connector_id`` the single active publisher for its channel."""
    who = _require_actor(actor, "enabling a publisher")
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    channel = str(row["channel"])
    other = _active_other(conn, channel, str(connector_id))
    if other is not None:
        raise _conflict(channel, other)
    stamp = _stamp(now)
    if not int(row["publisher_enabled"] or 0):
        conn.execute(
            "UPDATE channel_connectors SET publisher_enabled = 1, updated_at = ? WHERE connector_id = ?",
            (stamp, str(connector_id)),
        )
        audit.record(
            conn,
            "connector.publisher.enabled",
            actor=who,
            entity_type="channel_connector",
            entity_id=str(connector_id),
            detail={
                "channel": channel,
                "provider": str(row["provider"]),
                "reason": _clean(reason, 300),
            },
        )
    return get_connector(conn, str(connector_id)) or {}


def disable_publisher(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    actor: str,
    reason: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Stop ``connector_id`` being the active publisher for its channel."""
    who = _require_actor(actor, "disabling a publisher")
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    stamp = _stamp(now)
    if int(row["publisher_enabled"] or 0):
        conn.execute(
            "UPDATE channel_connectors SET publisher_enabled = 0, updated_at = ? WHERE connector_id = ?",
            (stamp, str(connector_id)),
        )
        audit.record(
            conn,
            "connector.publisher.disabled",
            actor=who,
            entity_type="channel_connector",
            entity_id=str(connector_id),
            detail={
                "channel": str(row["channel"]),
                "provider": str(row["provider"]),
                "reason": _clean(reason, 300),
            },
        )
    return get_connector(conn, str(connector_id)) or {}


def switch_publisher(
    conn: sqlite3.Connection,
    channel: str,
    connector_id: str,
    *,
    actor: str,
    reason: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Disable the current active publisher for ``channel`` and enable ``connector_id``."""
    who = _require_actor(actor, "switching the publisher")
    name = _channel(channel)
    target = _row(conn, connector_id)
    if target is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    if str(target["channel"]) != name:
        raise ConnectorError(
            f"connector {connector_id} belongs to {target['channel']}, not {name}",
            code="validation",
        )
    current = conn.execute(
        "SELECT * FROM channel_connectors WHERE channel = ? AND publisher_enabled = 1"
        " AND connector_id <> ?",
        (name, str(connector_id)),
    ).fetchone()
    stamp = _stamp(now)
    previous = get_connector(conn, str(current["connector_id"])) if current is not None else None
    if current is not None:
        conn.execute(
            "UPDATE channel_connectors SET publisher_enabled = 0, updated_at = ? WHERE connector_id = ?",
            (stamp, str(current["connector_id"])),
        )
    if not int(target["publisher_enabled"] or 0):
        conn.execute(
            "UPDATE channel_connectors SET publisher_enabled = 1, updated_at = ? WHERE connector_id = ?",
            (stamp, str(connector_id)),
        )
    audit.record(
        conn,
        "connector.publisher.switched",
        actor=who,
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={
            "channel": name,
            "from": previous["connector_id"] if previous else "",
            "from_provider": previous["provider"] if previous else "",
            "to": str(connector_id),
            "to_provider": str(target["provider"]),
            "reason": _clean(reason, 300),
        },
    )
    return {
        "channel": name,
        "previous": previous,
        "active": get_connector(conn, str(connector_id)) or {},
    }


# -- revocation, reconnection, rate limits, live verification ----------------


def revoke_connector(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    actor: str,
    reason: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Mark the connector's credential revoked and its status ``disabled``.

    Publisher enablement is left as the owner configured it; the dispatch gate refuses
    to send through a disabled connector until :func:`reconnect_connector` succeeds.
    """
    who = _require_actor(actor, "revoking a connector")
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    stamp = _stamp(now)
    detail_text = f"revoked by {who}: {_clean(reason, 300)}" if reason else f"revoked by {who}"
    conn.execute(
        "UPDATE channel_connectors SET revoked_at = ?, connected_status = 'disabled',"
        " last_health_check_at = ?, last_health_detail = ?, updated_at = ? WHERE connector_id = ?",
        (stamp, stamp, detail_text[:400], stamp, str(connector_id)),
    )
    conn.execute(
        "INSERT INTO connector_health_checks (connector_id, checked_at, status, detail, detail_json)"
        " VALUES (?, ?, 'disabled', ?, ?)",
        (str(connector_id), stamp, detail_text[:400], _json_text({"revoked": True, "actor": who})),
    )
    audit.record(
        conn,
        "connector.revoked",
        actor=who,
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={
            "channel": str(row["channel"]),
            "provider": str(row["provider"]),
            "reason": _clean(reason, 300),
        },
    )
    return get_connector(conn, str(connector_id)) or {}


def reconnect_connector(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    credential_ref: str = "",
    permission_scopes: Any = None,
    actor: str = "owner",
    adapter: Any = None,
    probe: bool = True,
    now: Any = "",
) -> dict[str, Any]:
    """Clear a revocation, optionally replace the credential/scopes, and re-check health."""
    who = _clean(actor, 60) or "owner"
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    channel = str(row["channel"])
    provider = str(row["provider"])
    stamp = _stamp(now)
    ref = _clean(credential_ref, 80) or str(row["credential_ref"] or "")
    if credential_ref:
        if not _SECRET_NAME_RE.match(ref):
            raise ConnectorError(
                "credential_ref must be the name of a vault secret, never the secret value itself",
                code="validation",
            )
        if conn.execute("SELECT 1 FROM secret_refs WHERE name = ?", (ref,)).fetchone() is None:
            raise ConnectorError(
                f"no secret named {ref!r} exists in the vault; store it first", code="validation"
            )
    scopes = (
        _validate_scopes(channel, provider, permission_scopes)
        if permission_scopes is not None
        else [str(s) for s in _json_load(row["permission_scopes_json"], [])]
    )
    conn.execute(
        "UPDATE channel_connectors SET credential_ref = ?, permission_scopes_json = ?,"
        " revoked_at = '', rate_limited_until = '', rate_limit_detail = '', updated_at = ?"
        " WHERE connector_id = ?",
        (ref, _json_text(scopes), stamp, str(connector_id)),
    )
    audit.record(
        conn,
        "connector.reconnected",
        actor=who,
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={"channel": channel, "provider": provider, "credential_ref": ref, "scopes": scopes},
    )
    health = None
    if probe:
        health = health_check(conn, connector_id, adapter=adapter, actor=who, now=stamp)
    return {"connector": get_connector(conn, str(connector_id)) or {}, "health": health}


def record_rate_limit(
    conn: sqlite3.Connection,
    connector_id: str,
    retry_after_seconds: int,
    *,
    detail: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Hold the connector until ``now + retry_after_seconds`` (an HTTP 429 answer)."""
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    try:
        seconds = int(retry_after_seconds)
    except (TypeError, ValueError):
        raise ConnectorError("retry_after_seconds must be a positive integer", code="validation") from None
    if seconds < 1:
        raise ConnectorError("retry_after_seconds must be a positive integer", code="validation")
    stamp = _stamp(now)
    moment = _moment(stamp) or datetime.now(timezone.utc)
    until = (moment + timedelta(seconds=seconds)).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE channel_connectors SET rate_limited_until = ?, rate_limit_detail = ?, updated_at = ?"
        " WHERE connector_id = ?",
        (until, _clean(detail, 300), stamp, str(connector_id)),
    )
    audit.record(
        conn,
        "connector.rate_limited",
        actor="system",
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={
            "channel": str(row["channel"]),
            "provider": str(row["provider"]),
            "retry_after_seconds": seconds,
            "rate_limited_until": until,
            "detail": _clean(detail, 300),
        },
    )
    return {
        "connector_id": str(connector_id),
        "retry_after_seconds": seconds,
        "rate_limited_until": until,
    }


def clear_rate_limit(
    conn: sqlite3.Connection, connector_id: str, *, actor: str = "owner", now: Any = ""
) -> dict[str, Any]:
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    stamp = _stamp(now)
    conn.execute(
        "UPDATE channel_connectors SET rate_limited_until = '', rate_limit_detail = '',"
        " updated_at = ? WHERE connector_id = ?",
        (stamp, str(connector_id)),
    )
    audit.record(
        conn,
        "connector.rate_limit_cleared",
        actor=_clean(actor, 60) or "owner",
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={"channel": str(row["channel"])},
    )
    return get_connector(conn, str(connector_id)) or {}


def record_live_verification(
    conn: sqlite3.Connection,
    connector_id: str,
    *,
    approval_ref: str,
    actor: str = "owner",
    detail: str = "",
    now: Any = "",
) -> dict[str, Any]:
    """Record an owner-authorised live test of the connector (roadmap R8 exit gate).

    This build never runs a live test itself. Without a non-empty ``approval_ref`` the
    call is refused (``code="approval_required"``); with one it stamps
    ``live_verified = 1`` and keeps the reference as evidence.
    """
    ref = _clean(approval_ref, 120)
    if not ref:
        raise ConnectorError(
            "a live connector test may be recorded only with an owner approval reference "
            "(roadmap R8: authorised live test only after owner approval)",
            code="approval_required",
        )
    who = _require_actor(actor, "recording a live verification")
    row = _row(conn, connector_id)
    if row is None:
        raise ConnectorError(f"no connector {connector_id}", code="not_found")
    stamp = _stamp(now)
    details = _json_load(row["detail_json"], {})
    details["live_verification"] = {
        "approval_ref": ref,
        "actor": who,
        "at": stamp,
        "detail": _clean(detail, 300),
    }
    conn.execute(
        "UPDATE channel_connectors SET live_verified = 1, live_verification_ref = ?,"
        " detail_json = ?, updated_at = ? WHERE connector_id = ?",
        (ref, _json_text(details), stamp, str(connector_id)),
    )
    audit.record(
        conn,
        "connector.live_verified",
        actor=who,
        entity_type="channel_connector",
        entity_id=str(connector_id),
        detail={
            "channel": str(row["channel"]),
            "provider": str(row["provider"]),
            "approval_ref": ref,
            "detail": _clean(detail, 300),
        },
    )
    return get_connector(conn, str(connector_id)) or {}


# -- dispatch gate and capability matrix -------------------------------------


def dispatch_gate(
    conn: sqlite3.Connection, channel: str, *, now: Any = ""
) -> dict[str, Any]:
    """Whether the Studio dispatcher may send on ``channel`` right now.

    ``applies`` is False when no connector row exists for the channel: the legacy
    Studio path is unchanged. When connector rows exist, only the single active
    publisher may send, its status must be ``connected`` and it must not be held by a
    rate limit.
    """
    name = _channel(channel)
    stamp = _stamp(now)
    rows = conn.execute(
        "SELECT * FROM channel_connectors WHERE channel = ? ORDER BY connector_id", (name,)
    ).fetchall()
    if not rows:
        return {
            "applies": False,
            "allowed": True,
            "outcome": "",
            "why": "",
            "connector_id": "",
            "retry_after_until": "",
        }
    active = next((row for row in rows if int(row["publisher_enabled"] or 0)), None)
    if active is None:
        return {
            "applies": True,
            "allowed": False,
            "outcome": "unavailable",
            "why": (
                f"no active publisher connector is enabled for {name}; enable exactly one "
                "connector before dispatch (FR-051)"
            ),
            "connector_id": "",
            "retry_after_until": "",
        }
    info = _connector_dict(active)
    if info["revoked_at"]:
        return {
            "applies": True,
            "allowed": False,
            "outcome": "unavailable",
            "why": (
                f"the active {name} publisher connector {info['connector_id']} was revoked at "
                f"{info['revoked_at']}; reconnect it before dispatch"
            ),
            "connector_id": info["connector_id"],
            "retry_after_until": "",
        }
    if info["connected_status"] != "connected":
        return {
            "applies": True,
            "allowed": False,
            "outcome": "unavailable",
            "why": (
                f"the active {name} publisher connector {info['connector_id']} is "
                f"{info['status_label'].lower()}: "
                + (info["last_health_detail"] or "run a connector health check")
            ),
            "connector_id": info["connector_id"],
            "retry_after_until": "",
        }
    limited_until = info["rate_limited_until"]
    if limited_until:
        now_moment = _moment(stamp)
        until_moment = _moment(limited_until)
        if now_moment is not None and until_moment is not None and until_moment > now_moment:
            return {
                "applies": True,
                "allowed": False,
                "outcome": "rate_limited",
                "why": (
                    f"the {name} publisher connector {info['connector_id']} is rate-limited "
                    f"until {limited_until}; no resend before then"
                ),
                "connector_id": info["connector_id"],
                "retry_after_until": limited_until,
            }
    return {
        "applies": True,
        "allowed": True,
        "outcome": "",
        "why": "",
        "connector_id": info["connector_id"],
        "retry_after_until": "",
    }


def connector_matrix(
    conn: sqlite3.Connection, *, refresh: bool = False, actor: str = "system", now: Any = ""
) -> dict[str, Any]:
    """The channel capability and permission matrix built from the connector rows."""
    stamp = _stamp(now)
    if refresh:
        for row in conn.execute("SELECT connector_id FROM channel_connectors").fetchall():
            health_check(conn, str(row["connector_id"]), actor=actor, now=stamp)
    channels: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {status: 0 for status in CONNECTOR_STATUSES}
    active_publishers: dict[str, str] = {}
    for name in CONNECTOR_CHANNELS:
        spec = PROVIDER_CATALOG[name]
        rows = [
            _connector_dict(row)
            for row in conn.execute(
                "SELECT * FROM channel_connectors WHERE channel = ?"
                " ORDER BY created_at, connector_id",
                (name,),
            ).fetchall()
        ]
        active = next((entry for entry in rows if entry["publisher_enabled"]), None)
        if active is not None:
            active_publishers[name] = active["connector_id"]
        status = active["connected_status"] if active is not None else "not_configured"
        counts[status] = counts.get(status, 0) + 1
        if active is None:
            reasons = [
                "no connector is registered for this channel"
                if not rows
                else "no active publisher is enabled for this channel (FR-051)"
            ]
        elif active["revoked_at"]:
            reasons = [f"the connector credential was revoked at {active['revoked_at']}"]
        else:
            reasons = [active["last_health_detail"]] if active["last_health_detail"] else []
        channels[name] = {
            "channel": name,
            "label": spec["label"],
            "provider": spec["provider"],
            "api_version": spec["api_version"],
            "docs_url": spec["docs_url"],
            "docs_retrieved_at": DOCS_RETRIEVED_AT,
            "required_scopes": list(spec["required_scopes"]),
            "optional_scopes": list(spec["optional_scopes"]),
            "granted_scopes": list(active["permission_scopes"]) if active else [],
            "missing_scopes": (
                list(active["missing_scopes"]) if active else list(spec["required_scopes"])
            ),
            "cost_model": spec["cost_model"],
            "fallback_mode": spec["fallback_mode"],
            "text_limit": spec["text_limit"],
            "requires_media": spec["requires_media"],
            "status": status,
            "status_label": STATUS_LABELS.get(status, status),
            "reasons": reasons,
            "active_connector_id": active["connector_id"] if active else "",
            "connectors": rows,
        }
    connected = [name for name, info in channels.items() if info["status"] == "connected"]
    return {
        "channels": channels,
        "counts": counts,
        "active_publishers": active_publishers,
        "connected": connected,
        "any_connected": bool(connected),
        "live_verified": [
            info["active_connector_id"]
            for info in channels.values()
            if info["active_connector_id"]
            and any(
                entry["connector_id"] == info["active_connector_id"] and entry["live_verified"]
                for entry in info["connectors"]
            )
        ],
        "legend": dict(STATUS_LABELS),
        "catalog_note": CATALOG_NOTE,
        "mock_adapters": True,
        "refreshed": bool(refresh),
        "checked_at": stamp,
    }
