"""Publishing and scheduling for the Studio (Phase 6, MB6-01..MB6-06).

This module owns the distance between an approved campaign and a post that exists on
a platform. The rules it is written to are the brief's §4.8 and §9 plus the backlog:

* **Six capability statuses from real checks only.** ``not_configured``, ``connected``,
  ``permission_missing``, ``publishing_unavailable``, ``error`` and ``disabled`` are
  computed from rows that exist (``social_accounts``, ``secret_refs``), from the
  scopes an account actually granted and from whether a verified adapter is registered
  in this build. A placeholder account — one with no active credential reference —
  is never reported as connected.
* **No adapter is invented.** None of the real platforms has a verified publishing
  adapter wired into the Studio in this build. An account that has an active secret
  and every scope still reports ``publishing_unavailable``: that is the honest state,
  and it is what routes the owner to the manual fallback (package + mark as posted).
  Only the ``mock`` platform used by tests and E2E has an adapter.
* **Frozen approvals are the gate.** A publication is planned against the active
  frozen approval, stores the approval id and content hash it was planned with, and
  every schedule / dispatch / mark-posted path re-verifies the approval live. Any
  material change invalidates it and blocks the publication with recovery text.
* **Idempotency is a database fact.** ``publication_records.idempotency_key`` is
  UNIQUE. Planning the same package twice returns the same row; every dispatch runs
  under that key; and a record that has been attempted before is reconciled through
  the platform's status lookup *before* anything is sent again, so a timed-out
  request that the platform accepted is never posted twice.
* **No success without the platform's own id.** ``external_id`` and ``url`` are only
  written from an adapter's accept response or its status lookup. A provider answer
  without an id is recorded as a failure, not a publication.
* **The owner's controls hold.** The master pause lives in ``publish_controls`` (the
  same ``*`` row the legacy distribute layer reads), per-platform holds sit beside it,
  and unattended scheduling only runs for a channel whose owner opted in to automatic
  publishing with a written reason and confirmation.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from lexbrief.creative import library as media_library
from lexbrief.jobs import JobStore
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import approval, audit, campaigns
from lexbrief.sysinfo import utc_now

__all__ = [
    "CAPABILITY_STATUSES",
    "MASTER",
    "PUBLICATION_STATES",
    "PUBLISH_JOB_KIND",
    "PUBLISH_WORKER",
    "PLATFORMS",
    "PLATFORM_CATALOG",
    "PublishingError",
    "STATUS_LABELS",
    "MockAdapter",
    "register_adapter",
    "reset_adapters",
    "get_adapter",
    "register_account",
    "get_account",
    "list_accounts",
    "disable_account",
    "enable_account",
    "evaluate_capability",
    "refresh_capability",
    "capability_matrix",
    "controls_state",
    "check_gate",
    "pause_control",
    "resume_control",
    "set_automatic",
    "wants_automatic",
    "to_utc",
    "local_time",
    "plan_publication",
    "validate_publication",
    "schedule_publication",
    "cancel_publication",
    "get_publication",
    "list_publications",
    "upcoming_publications",
    "publication_counts",
    "due_publications",
    "run_scheduler",
    "enqueue_dispatch",
    "dispatch_publication",
    "run_dispatch_job",
    "run_publish_queue",
    "verify_publication",
    "manual_package",
    "render_manual_package",
    "mark_posted",
]

#: Row in ``publish_controls`` that holds the master pause (shared with the legacy layer).
MASTER = "*"

#: The seven product platforms from the brief plus the test/E2E mock platform.
PLATFORMS: tuple[str, ...] = (
    "youtube",
    "linkedin",
    "instagram",
    "facebook",
    "x",
    "threads",
    "website",
    "mock",
)

#: The six statuses the brief allows, in the order the UI lists them.
CAPABILITY_STATUSES: tuple[str, ...] = (
    "not_configured",
    "connected",
    "permission_missing",
    "publishing_unavailable",
    "error",
    "disabled",
)

STATUS_LABELS: dict[str, str] = {
    "not_configured": "Not configured",
    "connected": "Connected",
    "permission_missing": "Permission missing",
    "publishing_unavailable": "Publishing unavailable",
    "error": "Error",
    "disabled": "Disabled",
}

#: Official API documentation links and the scopes each platform needs to publish.
#: ``adapter_implemented`` is False for every real platform in this build: no verified
#: Studio adapter exists, so an account that clears every other check lands on
#: ``publishing_unavailable`` rather than a simulated success.
PLATFORM_CATALOG: dict[str, dict[str, Any]] = {
    "youtube": {
        "label": "YouTube",
        "role": "Faceless documentaries, explainers, Shorts and visual investigations",
        "docs_url": "https://developers.google.com/youtube/v3/docs/videos/insert",
        "required_scopes": ("https://www.googleapis.com/auth/youtube.upload",),
        "optional_scopes": ("https://www.googleapis.com/auth/youtube.readonly",),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified YouTube upload adapter is wired into the Studio build. "
            "Uploading needs OAuth consent for the upload scope and costs quota "
            "(videos.insert). Use the manual fallback."
        ),
    },
    "linkedin": {
        "label": "LinkedIn",
        "role": "Professional analysis, legal and policy explainers, business insights, document carousels",
        "docs_url": "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api",
        "required_scopes": ("w_member_social",),
        "optional_scopes": ("openid", "profile"),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified LinkedIn posting adapter is wired into the Studio build. "
            "Member posting needs an OAuth token granted w_member_social. Use the manual fallback."
        ),
    },
    "instagram": {
        "label": "Instagram",
        "role": "Reels, carousels, concise visual explainers, Stories where supported",
        "docs_url": "https://developers.facebook.com/documentation/instagram-platform/content-publishing",
        "required_scopes": ("instagram_basic", "instagram_content_publish"),
        "optional_scopes": ("pages_show_list",),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified Instagram publishing adapter is wired into the Studio build. "
            "Content publishing requires a professional account, a media container and a "
            "public media URL. Use the manual fallback."
        ),
    },
    "facebook": {
        "label": "Facebook",
        "role": "Adapted videos, Reels, Page content and selected community posts",
        "docs_url": "https://developers.facebook.com/docs/pages-api/posts",
        "required_scopes": ("pages_manage_posts", "pages_read_engagement"),
        "optional_scopes": (),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified Facebook Page publishing adapter is wired into the Studio build. "
            "Use the manual fallback."
        ),
    },
    "x": {
        "label": "X",
        "role": "Timely commentary, evidence-backed threads and data-led observations",
        "docs_url": "https://docs.x.com/x-api/posts/creation",
        "required_scopes": ("tweet.read", "tweet.write", "users.read"),
        "optional_scopes": (),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified X posting adapter is wired into the Studio build, and the X API is "
            "metered per use; the zero-cost policy keeps X manual. Use the manual fallback."
        ),
    },
    "threads": {
        "label": "Threads",
        "role": "Conversational explanations and discussion adaptations",
        "docs_url": "https://developers.facebook.com/docs/threads/posts",
        "required_scopes": ("threads_basic", "threads_content_publish"),
        "optional_scopes": (),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "No verified Threads publishing adapter is wired into the Studio build. "
            "Use the manual fallback."
        ),
    },
    "website": {
        "label": "MohithBrief website",
        "role": "Canonical articles, source references, archive, search visibility, newsletter-ready content",
        "docs_url": "https://developers.cloudflare.com/pages/",
        "required_scopes": (),
        "optional_scopes": (),
        "supports_scheduling": True,
        "adapter_implemented": False,
        "adapter_note": (
            "The canonical website has its own export and Cloudflare Pages deploy path in "
            "the legacy lexbrief.distribute layer; no Studio posting adapter is wired here. "
            "Use the manual fallback or that deploy path."
        ),
    },
    "mock": {
        "label": "Mock platform (tests and E2E only)",
        "role": "Test double that accepts, times out after accepting, or reports status lookup",
        "docs_url": "",
        "required_scopes": ("mock.publish",),
        "optional_scopes": (),
        "supports_scheduling": True,
        "adapter_implemented": True,
        "adapter_note": (
            "Test/E2E platform only. Never presented as a real channel; a publication on "
            "mock exists to prove the pipeline, not to reach an audience."
        ),
    },
}

#: Docs/scope recording note shown on the capability matrix.
CATALOG_NOTE = (
    "Docs links and required scopes are recorded for each platform from the Phase 0 API "
    "research and the legacy distribute layer; they have not been exercised against a live "
    "developer app in this build. Re-confirm scope names against the official docs before "
    "an OAuth app is registered."
)

#: Publication record states (the CHECK in publication_records).
PUBLICATION_STATES: tuple[str, ...] = (
    "ready",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "needs_correction",
    "cancelled",
)

#: Job queue kind the scheduler and manual enqueue use for one dispatch.
PUBLISH_JOB_KIND = "publish.dispatch"

#: Worker identity stamped on a claimed publish job.
PUBLISH_WORKER = "publish-worker"

#: How long a paused dispatch job waits before the queue looks at it again.
DEFAULT_PAUSED_RETRY_MINUTES = 15.0

#: Recovery text for a timed-out attempt the platform did not confirm either way.
RECOVERY_TIMEOUT = (
    "A timed-out or failed request may still have been accepted by the platform. "
    "Nothing was retried blindly: run Verify (or dispatch again), which asks the "
    "platform for the publication by its idempotency key before sending anything."
)
RECOVERY_REJECTED = (
    "The platform refused the request. Read the platform's error, fix the payload or "
    "the account permission, then dispatch again."
)
RECOVERY_NO_ID = (
    "The platform answered without a publication id, so nothing was recorded as "
    "published. Check the platform dashboard yourself before trying again."
)
RECOVERY_APPROVAL = (
    "The frozen approval no longer matches the campaign content. Re-approve the "
    "campaign, then re-validate this publication before scheduling or sending."
)
RECOVERY_RATE_LIMITED = (
    "The platform rate-limited this channel (HTTP 429). The publication is held until "
    "the connector's retry-after time and is not resent before then; after that, "
    "dispatch again."
)
RECOVERY_TOKEN_REVOKED = (
    "The platform rejected the access token (HTTP 401). The connector was marked "
    "revoked; reconnect it with a fresh credential and re-verify its health before "
    "dispatching again."
)

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,119}$")


class PublishingError(ValueError):
    """A publishing operation was refused. ``code`` lets the API map the HTTP status."""

    def __init__(self, message: str, *, code: str = "invalid_request", errors: Any = None):
        super().__init__(message)
        self.code = str(code or "invalid_request")
        self.errors = errors


# -- small helpers -----------------------------------------------------------


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _json_load(raw: Any, default: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _platform(value: Any) -> str:
    name = str(value or "").strip().lower()
    if name not in PLATFORM_CATALOG:
        raise PublishingError(
            f"unknown platform {name or '(none)'!r}; expected one of: " + ", ".join(PLATFORMS),
            code="unknown_platform",
        )
    return name


def _now(now: Any = "") -> str:
    """Normalise a clock argument (or the real clock) to a UTC ISO-8601 string."""
    text = str(now or "").strip()
    if not text:
        return utc_now()
    moment = _parse_moment(text)
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_moment(text: str) -> datetime:
    raw = str(text or "").strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PublishingError(
            f"schedule_at must be an ISO date-time such as 2026-12-17T09:30, not {raw!r}",
            code="validation",
        ) from exc


#: Fixed-offset IANA zones that observe no daylight saving. ``zoneinfo`` on this Windows
#: host has no ``tzdata`` package, so these are exactly right (the same reasoning as
#: ``budget.IST``) and let the owner schedule in IST without a network or pip install.
#: DST-observing zones (Europe/London, America/New_York, ...) are deliberately absent:
#: a fixed offset for them would be wrong for half the year, so they are refused.
_FIXED_ZONES: dict[str, int] = {
    "UTC": 0,
    "Etc/UTC": 0,
    "GMT": 0,
    "Asia/Kolkata": 330,
    "Asia/Calcutta": 330,
    "Asia/Karachi": 300,
    "Asia/Dubai": 240,
    "Asia/Riyadh": 180,
    "Africa/Nairobi": 180,
    "Asia/Dhaka": 360,
    "Asia/Bangkok": 420,
    "Asia/Jakarta": 420,
    "Asia/Singapore": 480,
    "Asia/Hong_Kong": 480,
    "Asia/Shanghai": 480,
    "Asia/Manila": 480,
    "Asia/Tokyo": 540,
    "Asia/Seoul": 540,
    "Africa/Johannesburg": 120,
    "America/Phoenix": -420,
    "Pacific/Honolulu": -600,
    "America/Bogota": -300,
    "America/Lima": -300,
}


def _zone(name: Any) -> tzinfo:
    text = str(name or "").strip()
    if not text:
        raise PublishingError(
            "a timezone is required: pass an IANA name such as Asia/Kolkata",
            code="validation",
        )
    try:
        return ZoneInfo(text)
    except Exception:  # ZoneInfoNotFoundError / ValueError - fall through to fixed zones
        pass
    minutes = _FIXED_ZONES.get(text)
    if minutes is not None:
        return timezone(timedelta(minutes=minutes), text)
    raise PublishingError(
        f"unknown timezone {text!r}; use an IANA name such as Asia/Kolkata or UTC "
        "(this host has no tzdata package, so daylight-saving zones are not available)",
        code="validation",
    )


def to_utc(local_text: Any, tz_name: Any = "") -> str:
    """Convert a local schedule to the UTC instant stored on the publication.

    A naive date-time takes its offset from ``tz_name``; an offset-aware date-time is
    converted directly (and ``tz_name``, when given, is still validated so a typo is
    caught rather than stored).
    """
    moment = _parse_moment(str(local_text or "").strip())
    tz_text = str(tz_name or "").strip()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_zone(tz_text))
    elif tz_text:
        _zone(tz_text)
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def local_time(utc_text: Any, tz_name: Any) -> str:
    """Render a stored UTC instant in the publication's timezone for display."""
    if not str(utc_text or "").strip():
        return ""
    moment = _parse_moment(str(utc_text))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        return moment.astimezone(_zone(tz_name)).isoformat(timespec="minutes")
    except PublishingError:
        return moment.astimezone(timezone.utc).isoformat(timespec="minutes")


# -- adapters ----------------------------------------------------------------


class MockAdapter:
    """Deterministic test double for a publishing platform (MB6-03).

    ``outcome`` selects what :meth:`publish` does:

    ``accepted``                 stores the post and returns its id
    ``timeout_after_accept``     stores the post, then times out
    ``timeout_lost``             times out and stores nothing
    ``server_error_after_accept``stores the post, then answers 5xx
    ``server_error``             answers 5xx and stores nothing
    ``rejected``                 refuses the post with a detail message
    ``rejected_no_id``           answers "accepted" without a publication id

    :meth:`check` is the status lookup the dispatcher uses to reconcile: it reports
    the stored post for an idempotency key (or known external id), or not found.
    ``check_error`` makes the lookup itself fail, which the dispatcher must treat as
    "unknown — do not resend". ``probe_error`` makes the capability probe fail.
    """

    platform = "mock"

    def __init__(
        self,
        *,
        outcome: str = "accepted",
        check_error: str = "",
        probe_error: str = "",
        url_base: str = "https://mock.example.test/posts/",
    ) -> None:
        self.outcome = outcome
        self.check_error = check_error
        self.probe_error = probe_error
        self.url_base = url_base
        self.sent: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.posts: dict[str, dict[str, str]] = {}

    def probe(self, account: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.probe_error:
            return {"ok": False, "error": self.probe_error}
        return {"ok": True, "detail": "mock adapter answered its capability probe"}

    def _store(self, payload: dict[str, Any]) -> dict[str, str]:
        key = str(payload.get("idempotency_key") or "")
        post = self.posts.get(key)
        if post is None:
            external_id = deterministic_id("mock", key)
            post = {"external_id": external_id, "url": f"{self.url_base}{external_id}"}
            self.posts[key] = post
        return post

    def publish(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.sent.append(dict(payload))
        key = str(payload.get("idempotency_key") or "")
        outcome = self.outcome
        if outcome == "accepted":
            post = self._store(payload)
            return {"outcome": "accepted", **post}
        if outcome == "timeout_after_accept":
            self._store(payload)
            return {"outcome": "timeout", "detail": "mock timed out after accepting the post"}
        if outcome == "timeout_lost":
            return {"outcome": "timeout", "detail": "mock timed out and stored nothing"}
        if outcome == "server_error_after_accept":
            self._store(payload)
            return {"outcome": "server_error", "detail": "mock answered 503 after accepting"}
        if outcome == "server_error":
            return {"outcome": "server_error", "detail": "mock answered 503 and stored nothing"}
        if outcome == "rejected":
            return {"outcome": "rejected", "detail": "mock refused the post: validation failed"}
        if outcome == "rejected_no_id":
            return {"outcome": "accepted", "external_id": "", "url": ""}
        return {"outcome": "rejected", "detail": f"mock has no outcome named {outcome!r}"}

    def check(
        self,
        *,
        idempotency_key: str = "",
        external_id: str = "",
        **_: Any,
    ) -> dict[str, Any]:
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


#: Process-local adapter registry. Only the mock platform has a default adapter.
_ADAPTERS: dict[str, Any] = {"mock": MockAdapter()}


def register_adapter(platform: str, adapter: Any) -> None:
    """Register the adapter a dispatch on ``platform`` will use (tests inject mock ones)."""
    name = _platform(platform)
    if adapter is None:
        _ADAPTERS.pop(name, None)
        return
    _ADAPTERS[name] = adapter


def reset_adapters() -> None:
    """Back to the default registry: one fresh mock adapter, no real adapters."""
    _ADAPTERS.clear()
    _ADAPTERS["mock"] = MockAdapter()


def get_adapter(platform: str) -> Any | None:
    """The registered adapter for ``platform``, or None when this build has none."""
    return _ADAPTERS.get(str(platform or "").strip().lower())


# -- accounts on social_accounts --------------------------------------------


def _account_row(conn: sqlite3.Connection, account_id: str) -> Any:
    return conn.execute(
        "SELECT * FROM social_accounts WHERE account_id = ?", (str(account_id),)
    ).fetchone()


def _account_dict(row: Any) -> dict[str, Any]:
    status = str(row["status"] or "not_configured")
    return {
        "account_id": str(row["account_id"]),
        "platform": str(row["platform"]),
        "account_name": str(row["account_name"] or ""),
        "external_account_id": str(row["external_account_id"] or ""),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "secret_ref": str(row["secret_ref"] or ""),
        "scopes": [str(s) for s in _json_load(row["scopes_json"], [])],
        "detail": _json_load(row["detail_json"], {}),
        "last_checked_at": str(row["last_checked_at"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_account(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    row = _account_row(conn, account_id)
    return _account_dict(row) if row is not None else None


def list_accounts(conn: sqlite3.Connection, platform: str = "") -> list[dict[str, Any]]:
    if platform:
        rows = conn.execute(
            "SELECT * FROM social_accounts WHERE platform = ?"
            " ORDER BY platform, updated_at DESC, rowid DESC",
            (_platform(platform),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM social_accounts ORDER BY platform, updated_at DESC, rowid DESC"
        ).fetchall()
    return [_account_dict(row) for row in rows]


def _latest_account_row(conn: sqlite3.Connection, platform: str, account_id: str = "") -> Any:
    if account_id:
        row = _account_row(conn, account_id)
        if row is not None and str(row["platform"]) == platform:
            return row
        return None
    return conn.execute(
        "SELECT * FROM social_accounts WHERE platform = ?"
        " ORDER BY updated_at DESC, rowid DESC LIMIT 1",
        (platform,),
    ).fetchone()


def evaluate_capability(
    conn: sqlite3.Connection,
    platform: str,
    *,
    account_id: str = "",
    adapter: Any = None,
    probe: bool = True,
) -> dict[str, Any]:
    """One platform's capability, computed from rows that exist. Never invents ``connected``."""
    name = _platform(platform)
    entry = PLATFORM_CATALOG[name]
    row = _latest_account_row(conn, name, account_id)
    required = list(entry["required_scopes"])
    result: dict[str, Any] = {
        "platform": name,
        "label": entry["label"],
        "role": entry["role"],
        "status": "not_configured",
        "status_label": STATUS_LABELS["not_configured"],
        "reasons": [],
        "account_id": "",
        "account_name": "",
        "required_scopes": required,
        "granted_scopes": [],
        "missing_scopes": required,
        "secret_ref": "",
        "secret_state": "",
        "docs_url": entry["docs_url"],
        "adapter_implemented": bool(entry["adapter_implemented"]),
        "adapter_note": entry["adapter_note"],
        "checked_at": utc_now(),
    }
    if row is None:
        result["reasons"] = ["no account is registered for this platform"]
        return result

    account = _account_dict(row)
    result.update(
        {
            "account_id": account["account_id"],
            "account_name": account["account_name"],
            "granted_scopes": list(account["scopes"]),
            "missing_scopes": [s for s in required if s not in account["scopes"]],
            "secret_ref": account["secret_ref"],
        }
    )

    def settle(status: str, *reasons: str) -> dict[str, Any]:
        result["status"] = status
        result["status_label"] = STATUS_LABELS[status]
        result["reasons"] = [reason for reason in reasons if reason]
        return result

    if account["status"] == "disabled" or account["detail"].get("disabled"):
        marker = account["detail"].get("disabled") if isinstance(account["detail"], dict) else {}
        who = str((marker or {}).get("actor") or "an owner") if isinstance(marker, dict) else "an owner"
        why = str((marker or {}).get("reason") or "") if isinstance(marker, dict) else ""
        return settle("disabled", f"the account was disabled by {who}" + (f": {why}" if why else ""))

    secret_name = account["secret_ref"]
    if not secret_name:
        return settle("not_configured", "the account has no credential reference attached")
    secret = conn.execute(
        "SELECT status FROM secret_refs WHERE name = ?", (secret_name,)
    ).fetchone()
    if secret is None:
        result["secret_state"] = "missing"
        return settle(
            "not_configured",
            f"the credential reference {secret_name!r} is not in the vault",
        )
    secret_state = str(secret["status"] or "")
    result["secret_state"] = secret_state
    if secret_state != "active":
        return settle(
            "not_configured",
            f"the credential reference {secret_name!r} is {secret_state or 'inactive'}",
        )

    if result["missing_scopes"]:
        return settle(
            "permission_missing",
            "the account grant lacks required scope(s): " + ", ".join(result["missing_scopes"]),
        )

    resolved_adapter = adapter if adapter is not None else get_adapter(name)
    if resolved_adapter is None:
        return settle(
            "publishing_unavailable",
            f"no verified publishing adapter is implemented for {entry['label']} in this build; "
            "the API docs and required scopes are recorded and the manual fallback is available",
        )
    result["adapter_implemented"] = True

    if probe:
        probe_fn = getattr(resolved_adapter, "probe", None)
        if callable(probe_fn):
            try:
                answer = probe_fn(
                    {
                        "account_id": account["account_id"],
                        "platform": name,
                        "scopes": list(account["scopes"]),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - a failed probe is an honest Error state
                return settle("error", f"the adapter probe failed: {type(exc).__name__}: {exc}")
            if isinstance(answer, dict) and answer.get("ok") is False:
                return settle("error", str(answer.get("error") or "the adapter probe reported a failure"))
    else:
        detail = account["detail"]
        last_error = str(detail.get("last_error") or "") if isinstance(detail, dict) else ""
        if account["status"] == "error" and last_error:
            return settle("error", f"the last recorded check failed: {last_error}")

    return settle(
        "connected",
        "the account is registered, its credential reference is active, every required "
        "scope is granted and the adapter answered its check",
    )


def refresh_capability(
    conn: sqlite3.Connection,
    platform: str,
    *,
    actor: str = "system",
    adapter: Any = None,
    probe: bool = True,
) -> dict[str, Any]:
    """Run the real check for one platform and store its outcome on the account row."""
    name = _platform(platform)
    stamp = utc_now()
    evaluated = evaluate_capability(conn, name, adapter=adapter, probe=probe)
    account_id = evaluated.get("account_id") or ""
    if account_id:
        row = _account_row(conn, account_id)
        if row is not None:
            detail = _json_load(row["detail_json"], {})
            last_error = " | ".join(evaluated["reasons"]) if evaluated["status"] == "error" else ""
            if last_error:
                detail["last_error"] = last_error
            else:
                detail.pop("last_error", None)
            detail["last_check"] = {
                "status": evaluated["status"],
                "reasons": evaluated["reasons"],
                "at": stamp,
            }
            conn.execute(
                "UPDATE social_accounts SET status = ?, detail_json = ?, last_checked_at = ?,"
                " updated_at = ? WHERE account_id = ?",
                (
                    evaluated["status"],
                    _json_text(detail),
                    stamp,
                    stamp,
                    account_id,
                ),
            )
    audit.record(
        conn,
        "publishing.capability.checked",
        actor=actor,
        entity_type="social_account" if account_id else "platform",
        entity_id=account_id or name,
        detail={
            "platform": name,
            "status": evaluated["status"],
            "reasons": evaluated["reasons"],
        },
    )
    evaluated["checked_at"] = stamp
    return evaluated


def register_account(
    conn: sqlite3.Connection,
    *,
    platform: str,
    account_name: str,
    external_account_id: str = "",
    secret_ref: str = "",
    scopes: Any = None,
    detail: dict[str, Any] | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Create or update the account row for one platform identity.

    Registration records facts only — the platform, the account's name, the name of
    the vault reference that holds its credential and the scopes the grant carries.
    It never marks the account connected by itself: the status is computed by
    :func:`refresh_capability` from the rows that now exist.
    """
    name = _platform(platform)
    label = _text(account_name, 160)
    if not label:
        raise PublishingError("an account needs a name", code="validation")
    external = _text(external_account_id, 160)
    secret_name = _text(secret_ref, 80)
    if secret_name and conn.execute(
        "SELECT 1 FROM secret_refs WHERE name = ?", (secret_name,)
    ).fetchone() is None:
        raise PublishingError(
            f"no secret named {secret_name!r} exists in the vault; store it first or leave it blank",
            code="validation",
        )
    clean_scopes: list[str] = []
    if scopes is not None:
        if not isinstance(scopes, list):
            raise PublishingError("scopes must be a list of strings", code="validation")
        for item in scopes:
            scope = _text(item, 200)
            if scope and scope not in clean_scopes:
                clean_scopes.append(scope)
        if len(clean_scopes) > 50:
            raise PublishingError("scopes accepts at most 50 entries", code="validation")
    clean_detail: dict[str, Any] = {}
    if detail is not None:
        if not isinstance(detail, dict):
            raise PublishingError("detail must be an object", code="validation")
        clean_detail = dict(detail)

    account_id = deterministic_id("acc", name, external or label.lower())
    existing = _account_row(conn, account_id)
    stamp = utc_now()
    if existing is None:
        conn.execute(
            """
            INSERT INTO social_accounts (
                account_id, platform, account_name, external_account_id, status,
                secret_ref, scopes_json, detail_json, last_checked_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'not_configured', ?, ?, ?, '', ?, ?)
            """,
            (
                account_id,
                name,
                label,
                external,
                secret_name,
                _json_text(clean_scopes),
                _json_text(clean_detail),
                stamp,
                stamp,
            ),
        )
    else:
        # Keep an explicit disable across a re-registration; everything else is replaced.
        previous = _json_load(existing["detail_json"], {})
        if "disabled" in previous and "disabled" not in clean_detail:
            clean_detail["disabled"] = previous["disabled"]
        conn.execute(
            "UPDATE social_accounts SET account_name = ?, external_account_id = ?,"
            " secret_ref = ?, scopes_json = ?, detail_json = ?, updated_at = ?"
            " WHERE account_id = ?",
            (
                label,
                external,
                secret_name,
                _json_text(clean_scopes),
                _json_text(clean_detail),
                stamp,
                account_id,
            ),
        )
    capability = evaluate_capability(conn, name, account_id=account_id, probe=True)
    row = _account_row(conn, account_id)
    detail_now = _json_load(row["detail_json"], {})
    if capability["status"] == "disabled":
        detail_now["disabled"] = {
            "actor": str(clean_detail.get("disabled", {}).get("actor") or "owner"),
            "reason": str(clean_detail.get("disabled", {}).get("reason") or ""),
            "at": str(clean_detail.get("disabled", {}).get("at") or stamp),
        }
    else:
        detail_now.pop("disabled", None)
    detail_now["last_check"] = {
        "status": capability["status"],
        "reasons": capability["reasons"],
        "at": stamp,
    }
    conn.execute(
        "UPDATE social_accounts SET status = ?, detail_json = ?, last_checked_at = ?,"
        " updated_at = ? WHERE account_id = ?",
        (capability["status"], _json_text(detail_now), stamp, stamp, account_id),
    )
    audit.record(
        conn,
        "publishing.account.registered" if existing is None else "publishing.account.updated",
        actor=actor,
        entity_type="social_account",
        entity_id=account_id,
        detail={
            "platform": name,
            "account_name": label,
            "external_account_id": external,
            "secret_ref": secret_name,
            "scopes": clean_scopes,
            "status": capability["status"],
        },
    )
    capability = evaluate_capability(conn, name, account_id=account_id, probe=False)
    return {
        "created": existing is None,
        "account": get_account(conn, account_id) or {},
        "capability": capability,
    }


def disable_account(
    conn: sqlite3.Connection, account_id: str, *, actor: str, reason: str = ""
) -> dict[str, Any]:
    who = _text(actor, 60)
    if not who:
        raise PublishingError("disabling an account needs an actor", code="missing_actor")
    row = _account_row(conn, account_id)
    if row is None:
        raise PublishingError(f"no account {account_id}", code="not_found")
    stamp = utc_now()
    detail = _json_load(row["detail_json"], {})
    detail["disabled"] = {"actor": who, "reason": _text(reason, 300), "at": stamp}
    conn.execute(
        "UPDATE social_accounts SET status = 'disabled', detail_json = ?, last_checked_at = ?,"
        " updated_at = ? WHERE account_id = ?",
        (_json_text(detail), stamp, stamp, str(row["account_id"])),
    )
    audit.record(
        conn,
        "publishing.account.disabled",
        actor=who,
        entity_type="social_account",
        entity_id=str(row["account_id"]),
        detail={"platform": str(row["platform"]), "reason": _text(reason, 300)},
    )
    return get_account(conn, str(row["account_id"])) or {}


def enable_account(
    conn: sqlite3.Connection, account_id: str, *, actor: str
) -> dict[str, Any]:
    who = _text(actor, 60)
    if not who:
        raise PublishingError("enabling an account needs an actor", code="missing_actor")
    row = _account_row(conn, account_id)
    if row is None:
        raise PublishingError(f"no account {account_id}", code="not_found")
    detail = _json_load(row["detail_json"], {})
    detail.pop("disabled", None)
    # Clear the stored disabled status before the capability is recomputed; otherwise
    # evaluate_capability would read the old status back and settle on "disabled".
    conn.execute(
        "UPDATE social_accounts SET status = 'not_configured', detail_json = ?,"
        " updated_at = ? WHERE account_id = ?",
        (_json_text(detail), utc_now(), str(row["account_id"])),
    )
    capability = refresh_capability(conn, str(row["platform"]), actor=who)
    audit.record(
        conn,
        "publishing.account.enabled",
        actor=who,
        entity_type="social_account",
        entity_id=str(row["account_id"]),
        detail={"platform": str(row["platform"]), "status": capability["status"]},
    )
    return {"account": get_account(conn, str(row["account_id"])) or {}, "capability": capability}


def capability_matrix(
    conn: sqlite3.Connection, *, refresh: bool = False, actor: str = "system"
) -> dict[str, Any]:
    """Every platform's capability status. Read-only unless ``refresh`` is True.

    With ``refresh=False`` nothing is written and no adapter is probed: each status is
    recomputed from the rows on disk (so a revoked secret or missing scope shows at
    once) and a previously recorded probe failure stays visible as ``error``.
    """
    if refresh:
        for name in PLATFORMS:
            if conn.execute(
                "SELECT 1 FROM social_accounts WHERE platform = ?", (name,)
            ).fetchone() is not None:
                refresh_capability(conn, name, actor=actor)
    platforms: dict[str, dict[str, Any]] = {}
    for name in PLATFORMS:
        info = evaluate_capability(conn, name, probe=False)
        if refresh:
            info["checked_at"] = utc_now()
        platforms[name] = info
    counts = {status: 0 for status in CAPABILITY_STATUSES}
    for info in platforms.values():
        counts[info["status"]] = counts.get(info["status"], 0) + 1
    controls = controls_state(conn)
    return {
        "platforms": platforms,
        "counts": counts,
        "connected": [name for name, info in platforms.items() if info["status"] == "connected"],
        "any_connected": any(info["status"] == "connected" for info in platforms.values()),
        "legend": dict(STATUS_LABELS),
        "catalog_note": CATALOG_NOTE,
        "master_paused": bool(controls["paused"]),
        "automatic_platforms": [
            name for name, entry in controls["platforms"].items() if entry["automatic"]
        ],
        "refreshed": bool(refresh),
        "checked_at": utc_now(),
    }


# -- owner controls (shared publish_controls table) -------------------------


def _control(conn: sqlite3.Connection, platform: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT platform, paused, automatic, reason, actor, changed_at"
        " FROM publish_controls WHERE platform = ?",
        (platform,),
    ).fetchone()
    if row is None:
        return {
            "platform": platform,
            "paused": False,
            "automatic": False,
            "reason": "",
            "actor": "",
            "changed_at": "",
        }
    return {
        "platform": platform,
        "paused": bool(int(row["paused"] or 0)),
        "automatic": bool(int(row["automatic"] or 0)),
        "reason": str(row["reason"] or ""),
        "actor": str(row["actor"] or ""),
        "changed_at": str(row["changed_at"] or ""),
    }


def controls_state(conn: sqlite3.Connection) -> dict[str, Any]:
    """The studio view of the publish controls. Writes nothing.

    Reads the same ``publish_controls`` rows the legacy distribute layer uses, so the
    master pause is one switch across both layers.
    """
    master = _control(conn, MASTER)
    platforms: dict[str, dict[str, Any]] = {}
    for name in PLATFORMS:
        row = _control(conn, name)
        platforms[name] = {
            "platform": name,
            "paused": row["paused"],
            "automatic": row["automatic"],
            "blocked": master["paused"] or row["paused"],
            "reason": row["reason"],
            "actor": row["actor"],
            "changed_at": row["changed_at"],
        }
    held = [name for name, entry in platforms.items() if entry["blocked"]]
    loose = [name for name, entry in platforms.items() if entry["automatic"]]
    return {
        "paused": master["paused"],
        "reason": master["reason"],
        "actor": master["actor"],
        "changed_at": master["changed_at"],
        "platforms": platforms,
        "blocked_platforms": held,
        "automatic_platforms": loose,
        "summary": (
            "the master pause is on: nothing leaves this machine, and no platform was contacted"
            if master["paused"]
            else (
                "no pause: every channel may send when asked by the owner"
                if not held
                else "no master pause; held per platform: " + ", ".join(held)
            )
        ),
    }


def check_gate(conn: sqlite3.Connection, platform: str) -> dict[str, Any]:
    """Whether an outbound action on ``platform`` may proceed right now."""
    name = _platform(platform)
    master = _control(conn, MASTER)
    entry = _control(conn, name)
    if master["paused"]:
        return {
            "allowed": False,
            "kind": "paused",
            "platform": name,
            "master": True,
            "why": "the master pause is on: nothing leaves this machine, and no platform was contacted"
            + (f" (reason: {master['reason']})" if master["reason"] else ""),
            "automatic": entry["automatic"],
        }
    if entry["paused"]:
        return {
            "allowed": False,
            "kind": "paused",
            "platform": name,
            "master": False,
            "why": f"{name} is held on its own: "
            + (entry["reason"] or "no reason was given"),
            "automatic": entry["automatic"],
        }
    return {
        "allowed": True,
        "kind": "clear",
        "platform": name,
        "master": False,
        "why": "",
        "automatic": entry["automatic"],
    }


def _control_target(platform: Any) -> str:
    raw = str(platform or "").strip().lower()
    if raw in ("", "*", "master", "all"):
        return MASTER
    return _platform(raw)


def _upsert_control(
    conn: sqlite3.Connection,
    platform: str,
    *,
    paused: bool | None = None,
    automatic: bool | None = None,
    reason: str,
    actor: str,
    stamp: str,
) -> None:
    current = _control(conn, platform)
    next_paused = current["paused"] if paused is None else bool(paused)
    next_automatic = current["automatic"] if automatic is None else bool(automatic)
    conn.execute(
        """
        INSERT INTO publish_controls (platform, paused, automatic, reason, actor, changed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(platform) DO UPDATE SET
            paused = excluded.paused,
            automatic = excluded.automatic,
            reason = excluded.reason,
            actor = excluded.actor,
            changed_at = excluded.changed_at
        """,
        (
            platform,
            1 if next_paused else 0,
            1 if next_automatic else 0,
            _text(reason, 400),
            _text(actor, 60),
            stamp,
        ),
    )


def pause_control(
    conn: sqlite3.Connection,
    *,
    actor: str,
    reason: str = "",
    platform: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Turn on the master pause (default) or hold one platform. Needs an actor."""
    target = _control_target(platform)
    who = _text(actor, 60)
    if not who:
        raise PublishingError(
            "a pause needs an actor: the row is what tells you who stopped publishing",
            code="missing_actor",
        )
    stamp = _text(at, 40) or utc_now()
    _upsert_control(conn, target, paused=True, reason=reason, actor=who, stamp=stamp)
    audit.record(
        conn,
        "publishing.controls.paused",
        actor=who,
        entity_type="publish_control",
        entity_id=target,
        detail={"platform": target, "master": target == MASTER, "reason": _text(reason, 400)},
    )
    return controls_state(conn)


def resume_control(
    conn: sqlite3.Connection,
    *,
    actor: str,
    reason: str = "",
    platform: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Lift the master pause (default) or one platform's hold. Automatic is left as it was."""
    target = _control_target(platform)
    who = _text(actor, 60)
    if not who:
        raise PublishingError(
            "resuming needs an actor, so the trail says who let traffic through",
            code="missing_actor",
        )
    stamp = _text(at, 40) or utc_now()
    _upsert_control(conn, target, paused=False, reason=reason, actor=who, stamp=stamp)
    audit.record(
        conn,
        "publishing.controls.resumed",
        actor=who,
        entity_type="publish_control",
        entity_id=target,
        detail={"platform": target, "master": target == MASTER, "reason": _text(reason, 400)},
    )
    return controls_state(conn)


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
    """Opt one channel in or out of unattended publishing. On takes confirm + reason."""
    name = _platform(platform)
    who = _text(actor, 60)
    if not who:
        raise PublishingError("changing a publish control needs an actor", code="missing_actor")
    if enabled:
        if not confirm:
            raise PublishingError(
                f"automatic publishing on {name} is an owner decision and needs confirmation: "
                "pass confirm=true with a written reason. Nothing was changed.",
                code="needs_confirmation",
            )
        if not _text(reason, 400):
            raise PublishingError(
                f"opting {name} in to unattended publishing needs a written reason; "
                "the row is the audit trail. Nothing was changed.",
                code="needs_reason",
            )
    stamp = _text(at, 40) or utc_now()
    _upsert_control(
        conn, name, automatic=bool(enabled), reason=reason, actor=who, stamp=stamp
    )
    audit.record(
        conn,
        "publishing.controls.automatic",
        actor=who,
        entity_type="publish_control",
        entity_id=name,
        detail={"platform": name, "automatic": bool(enabled), "reason": _text(reason, 400)},
    )
    return controls_state(conn)


def wants_automatic(conn: sqlite3.Connection, platform: str) -> bool:
    """Whether unattended scheduling may act on this channel."""
    return bool(_control(conn, _platform(platform))["automatic"])


# -- publication records -----------------------------------------------------


def _record_dict(row: Any) -> dict[str, Any]:
    detail = _json_load(row["detail_json"], {})
    validation = _json_load(row["validation_json"], {})
    schedule_utc = str(row["schedule_at"] or "")
    tz = str(row["schedule_tz"] or "")
    return {
        "publication_id": str(row["publication_id"]),
        "campaign_id": str(row["campaign_id"]),
        "platform": str(row["platform"]),
        "platform_label": PLATFORM_CATALOG.get(str(row["platform"]), {}).get("label", str(row["platform"])),
        "account_id": str(row["account_id"] or ""),
        "content_item_id": str(row["content_item_id"] or ""),
        "content_version": int(row["content_version"] or 0),
        "title": str(row["title"] or ""),
        "schedule_at": schedule_utc,
        "schedule_tz": tz,
        "schedule_local": str(row["schedule_local"] or ""),
        "schedule_display": local_time(schedule_utc, tz) if schedule_utc and tz else schedule_utc,
        "disclosures": _json_load(row["disclosures_json"], []),
        "media_refs": _json_load(row["media_refs_json"], []),
        "approval_id": str(row["approval_id"] or ""),
        "approval_hash": str(row["approval_hash"] or ""),
        "validation": validation,
        "validation_status": "valid" if validation.get("valid") is True else "needs_correction",
        "state": str(row["state"]),
        "idempotency_key": str(row["idempotency_key"]),
        "external_id": str(row["external_id"] or ""),
        "url": str(row["url"] or ""),
        "attempts": int(row["attempts"] or 0),
        "last_attempt_at": str(row["last_attempt_at"] or ""),
        "error": str(row["error"] or ""),
        "recovery": str(row["recovery"] or ""),
        "verified": bool(int(row["verified"] or 0)),
        "verify_detail": str(row["verify_detail"] or ""),
        "published_at": str(row["published_at"] or ""),
        "detail": detail,
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_publication(conn: sqlite3.Connection, publication_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM publication_records WHERE publication_id = ?",
        (str(publication_id or ""),),
    ).fetchone()
    return _record_dict(row) if row is not None else None


def _by_idempotency(conn: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM publication_records WHERE idempotency_key = ?", (str(key),)
    ).fetchone()
    return _record_dict(row) if row is not None else None


def list_publications(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "",
    platform: str = "",
    state: str = "",
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if campaign_id:
        clauses.append("campaign_id = ?")
        params.append(str(campaign_id))
    if platform:
        clauses.append("platform = ?")
        params.append(str(platform).strip().lower())
    if state:
        clauses.append("state = ?")
        params.append(str(state).strip().lower())
    query = "SELECT * FROM publication_records"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY COALESCE(NULLIF(schedule_at, ''), created_at) DESC, rowid DESC LIMIT ?"
    params.append(max(1, min(int(limit or 100), 500)))
    return [_record_dict(row) for row in conn.execute(query, params).fetchall()]


def upcoming_publications(
    conn: sqlite3.Connection, *, now: Any = "", limit: int = 20
) -> list[dict[str, Any]]:
    """Scheduled publications at or after ``now``, soonest first."""
    stamp = _now(now)
    rows = conn.execute(
        "SELECT * FROM publication_records WHERE state = 'scheduled' AND schedule_at <> ''"
        " AND schedule_at >= ? ORDER BY schedule_at ASC, rowid ASC LIMIT ?",
        (stamp, max(1, min(int(limit or 20), 100))),
    ).fetchall()
    return [_record_dict(row) for row in rows]


def publication_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {state: 0 for state in PUBLICATION_STATES}
    for row in conn.execute(
        "SELECT state, COUNT(*) AS n FROM publication_records GROUP BY state"
    ).fetchall():
        counts[str(row["state"])] = int(row["n"])
    counts["total"] = sum(counts[state] for state in PUBLICATION_STATES)
    return counts


def _update_record(
    conn: sqlite3.Connection, publication_id: str, fields: dict[str, Any], *, stamp: str
) -> None:
    payload = dict(fields)
    payload["updated_at"] = stamp
    columns = ", ".join(f"{name} = ?" for name in payload)
    conn.execute(
        f"UPDATE publication_records SET {columns} WHERE publication_id = ?",
        [*payload.values(), str(publication_id)],
    )


def _frozen_entry(frozen: dict[str, Any], item_id: str) -> dict[str, Any] | None:
    for entry in frozen.get("content") or []:
        if isinstance(entry, dict) and str(entry.get("item_id")) == str(item_id):
            return entry
    return None


def _normalise_refs(value: Any) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PublishingError("media_refs must be a list", code="validation")
    if len(value) > 100:
        raise PublishingError("media_refs accepts at most 100 entries", code="validation")
    return list(value)


def _ref_label(ref: Any) -> tuple[str, str]:
    """(asset_id, raw json) for one frozen media reference."""
    if isinstance(ref, dict):
        asset_id = str(ref.get("asset_id") or ref.get("id") or "").strip()
        return asset_id, _json_text(ref)
    text = str(ref or "").strip()
    return text, _json_text(text)


def _refs_equal(left: list[Any], right: list[Any]) -> bool:
    return sorted(_ref_label(item)[1] for item in left) == sorted(
        _ref_label(item)[1] for item in right
    )


def _string_list(value: Any, field: str, *, limit: int = 100) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PublishingError(f"{field} must be a list of strings", code="validation")
    out: list[str] = []
    for item in value:
        text = _text(item, 300)
        if text:
            out.append(text)
    if len(out) > limit:
        raise PublishingError(f"{field} accepts at most {limit} entries", code="validation")
    return out


def _frozen_schedule_utc(frozen: dict[str, Any]) -> tuple[str, str]:
    """(utc instant or '', error). The schedule the approval froze, if it froze one."""
    raw = str(frozen.get("schedule_at") or "").strip()
    if not raw:
        return "", ""
    try:
        return to_utc(raw, str(frozen.get("schedule_tz") or "").strip()), ""
    except PublishingError as exc:
        return "", str(exc)


def _schedule_timezone(record: dict[str, Any], frozen: dict[str, Any], tz: str) -> str:
    return _text(tz, 64) or str(record.get("schedule_tz") or "") or str(
        frozen.get("schedule_tz") or ""
    )


def _validation(
    conn: sqlite3.Connection,
    *,
    approval_row: dict[str, Any],
    frozen: dict[str, Any],
    platform: str,
    content_item_id: str,
    content_version: int,
    disclosures: list[str],
    media_refs: list[Any],
    schedule_utc: str,
    schedule_tz: str,
) -> dict[str, Any]:
    """Check one publication's package against the frozen approval and the world."""
    checks: list[dict[str, Any]] = []

    def add(check_id: str, ok: bool, detail: str, *, level: str = "error") -> None:
        checks.append({"id": check_id, "ok": bool(ok), "level": level, "detail": detail})

    add(
        "approval_valid",
        True,
        f"approval {approval_row['approval_id']} matches the campaign's current content "
        f"(hash {str(approval_row.get('content_hash') or '')[:12]}…)",
    )

    targets = [str(item).strip().lower() for item in (frozen.get("platform_targets") or [])]
    add(
        "platform_targeted",
        platform in targets,
        f"{platform} is in the approved platform targets"
        if platform in targets
        else (
            f"{platform} is not in the approved platform targets "
            f"({', '.join(targets) if targets else 'none were frozen'}); re-approve with this target"
        ),
    )

    entry = _frozen_entry(frozen, content_item_id)
    if entry is None:
        add(
            "content_frozen",
            False,
            f"content item {content_item_id} is not part of the frozen approval",
        )
    elif entry.get("missing"):
        add("content_frozen", False, f"content item {content_item_id} no longer exists")
    elif entry.get("missing_version") or not entry.get("found"):
        add(
            "content_frozen",
            False,
            f"version {content_version} of content item {content_item_id} is missing from "
            "content_versions",
        )
    else:
        pinned = int(entry.get("pinned_version") or 0)
        add(
            "content_frozen",
            True,
            f"content item {content_item_id} version {pinned} is pinned in the approval",
        )
        body = str(entry.get("body") or "") or str(entry.get("headline") or "")
        add(
            "content_present",
            bool(body.strip()),
            "the frozen content has text"
            if body.strip()
            else "the frozen content version is empty; there is nothing to publish",
        )

    frozen_disclosures = [str(item) for item in (frozen.get("disclosures") or [])]
    same_disclosures = sorted(disclosures) == sorted(frozen_disclosures)
    add(
        "disclosures",
        same_disclosures,
        "disclosure fields match the approval"
        if same_disclosures
        else "disclosures differ from what the approval froze "
        + f"({len(disclosures)} given, {len(frozen_disclosures)} frozen); re-approve the campaign",
    )

    frozen_media = list(frozen.get("media_refs") or [])
    same_media = _refs_equal(media_refs, frozen_media)
    add(
        "media_refs",
        same_media,
        "media references match the approval"
        if same_media
        else "media references differ from what the approval froze; re-approve the campaign",
    )
    missing_assets: list[str] = []
    for ref in media_refs:
        asset_id, _raw = _ref_label(ref)
        if not asset_id:
            continue
        asset = media_library.get_asset(conn, asset_id)
        if asset is None:
            missing_assets.append(f"{asset_id} is not in the media library")
            continue
        path = str(asset.get("path") or "")
        if path and not Path(path).is_file():
            missing_assets.append(f"the file for asset {asset_id} is missing on disk")
    add(
        "media_available",
        not missing_assets,
        "every referenced media asset exists"
        if not missing_assets
        else "; ".join(missing_assets),
    )

    frozen_utc, frozen_error = _frozen_schedule_utc(frozen)
    if frozen_error:
        add("schedule", False, f"the approval's frozen schedule is unreadable: {frozen_error}")
    elif schedule_utc and frozen_utc and schedule_utc != frozen_utc:
        add(
            "schedule",
            False,
            f"the scheduled time ({schedule_utc}) differs from the time frozen at approval "
            f"({frozen_utc}); re-approve the campaign to change the schedule",
        )
    elif schedule_utc and frozen_utc:
        add("schedule", True, f"the scheduled time matches the frozen approval ({frozen_utc})")
    elif schedule_utc:
        add(
            "schedule",
            True,
            "no schedule was frozen at approval; the publication records its time: "
            f"{schedule_utc} ({schedule_tz or 'UTC'})",
            level="info",
        )

    capability = evaluate_capability(conn, platform, probe=True)
    connected = capability["status"] == "connected"
    add(
        "channel",
        connected,
        f"channel is {capability['status_label']}: the adapter can send this publication"
        if connected
        else f"channel is {capability['status_label']}: {'; '.join(capability['reasons'])}. "
        "Automatic sending is unavailable; the manual fallback (package + mark as posted) works.",
        level="info" if connected else "warning",
    )

    errors = [c["detail"] for c in checks if not c["ok"] and c["level"] == "error"]
    warnings = [c["detail"] for c in checks if not c["ok"] and c["level"] == "warning"]
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "approval_id": approval_row["approval_id"],
        "content_hash": approval_row["content_hash"],
        "capability": {
            "status": capability["status"],
            "label": capability["status_label"],
            "reasons": capability["reasons"],
        },
        "checked_at": utc_now(),
    }


def _live_approval(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    verdict = approval.verify_approval(conn, campaign_id)
    if not verdict["valid"]:
        raise PublishingError(
            f"approval is not valid for campaign {campaign_id}: {verdict['reason']}",
            code="approval_required",
        )
    active = approval.active_approval(conn, campaign_id)
    if active is None:  # verify_approval already required it
        raise PublishingError(
            f"approval is not valid for campaign {campaign_id}: no active approval",
            code="approval_required",
        )
    return active


def plan_publication(
    conn: sqlite3.Connection,
    campaign_id: str,
    *,
    platform: str,
    content_item_id: str = "",
    schedule_at: str = "",
    schedule_tz: str = "",
    disclosures: Any = None,
    media_refs: Any = None,
    account_id: str = "",
    idempotency_key: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Create (or return) the publication record for one approved platform package.

    Planning never sends anything. It captures the campaign, the pinned content version,
    the disclosure fields and media references the approval froze, the schedule in UTC
    plus its timezone, the approval id and hash, and a validation report. A package
    that fails validation is stored as ``needs_correction`` with the reasons in it.
    """
    name = _platform(platform)
    campaign = campaigns.get_campaign(conn, str(campaign_id))
    if campaign is None:
        raise PublishingError(f"no campaign {campaign_id}", code="not_found")
    if campaign["state"] not in (
        "APPROVED",
        "SCHEDULED",
        "PUBLISHING",
        "PUBLISHED",
        "ANALYTICS_COLLECTION",
        "COMPLETED",
    ):
        raise PublishingError(
            f"campaign {campaign_id} is {campaign['state']}; only an approved campaign can "
            "have publications planned",
            code="invalid_state",
        )
    approval_row = _live_approval(conn, str(campaign_id))
    frozen = approval_row["frozen"]
    content = [entry for entry in (frozen.get("content") or []) if isinstance(entry, dict)]

    item_id = _text(content_item_id, 120)
    if not item_id:
        if len(content) == 1:
            item_id = str(content[0].get("item_id") or "")
        else:
            raise PublishingError(
                "content_item_id is required: the frozen approval carries "
                f"{len(content)} content items",
                code="validation",
            )
    entry = _frozen_entry(frozen, item_id)
    version = int(entry.get("pinned_version") or 0) if entry is not None else 0

    if idempotency_key:
        clean_key = _text(idempotency_key, 120)
        if not _KEY_RE.match(clean_key):
            raise PublishingError(
                "idempotency_key must be 8-120 characters of letters, digits, '.', '_', ':' or '-'",
                code="validation",
            )
        key = clean_key
    else:
        key = deterministic_id("idem", campaign_id, name, item_id, version)
    existing = _by_idempotency(conn, key)
    if existing is not None:
        return {
            "created": False,
            "publication": existing,
            "validation": existing["validation"],
        }

    if account_id:
        account = get_account(conn, account_id)
        if account is None or account["platform"] != name:
            raise PublishingError(
                f"no {name} account {account_id}", code="not_found"
            )
    chosen_account = account_id
    if not chosen_account:
        latest = _latest_account_row(conn, name)
        if latest is not None:
            chosen_account = str(latest["account_id"])

    frozen_disclosures = [str(item) for item in (frozen.get("disclosures") or [])]
    chosen_disclosures = (
        frozen_disclosures
        if disclosures is None
        else _string_list(disclosures, "disclosures")
    )
    frozen_media = list(frozen.get("media_refs") or [])
    chosen_media = frozen_media if media_refs is None else _normalise_refs(media_refs)

    frozen_at = str(frozen.get("schedule_at") or "").strip()
    frozen_tz = str(frozen.get("schedule_tz") or "").strip()
    local_text = _text(schedule_at, 40) or frozen_at
    tz_text = _text(schedule_tz, 64) or frozen_tz
    schedule_utc = ""
    schedule_local = ""
    schedule_error = ""
    if local_text:
        try:
            schedule_utc = to_utc(local_text, tz_text)
            schedule_local = local_text
            if not tz_text:
                tz_text = "UTC"
        except PublishingError as exc:
            schedule_error = str(exc)

    validation = _validation(
        conn,
        approval_row=approval_row,
        frozen=frozen,
        platform=name,
        content_item_id=item_id,
        content_version=version,
        disclosures=chosen_disclosures,
        media_refs=chosen_media,
        schedule_utc=schedule_utc,
        schedule_tz=tz_text,
    )
    if schedule_error:
        validation["checks"].append(
            {
                "id": "schedule_format",
                "ok": False,
                "level": "error",
                "detail": f"the schedule could not be read: {schedule_error}",
            }
        )
        validation["errors"].append(f"the schedule could not be read: {schedule_error}")
        validation["valid"] = False

    stamp = utc_now()
    publication_id = deterministic_id("pub", key)
    title = str((entry or {}).get("headline") or (entry or {}).get("item_title") or campaign["title"])
    state = "ready" if validation["valid"] else "needs_correction"
    detail = {"planned_by": _text(actor, 60) or "owner", "planned_at": stamp}
    conn.execute(
        """
        INSERT INTO publication_records (
            publication_id, campaign_id, platform, account_id, content_item_id,
            content_version, title, schedule_at, schedule_tz, schedule_local,
            disclosures_json, media_refs_json, approval_id, approval_hash,
            validation_json, state, idempotency_key, detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            publication_id,
            str(campaign_id),
            name,
            chosen_account,
            item_id,
            version,
            _text(title, 300),
            schedule_utc,
            tz_text,
            _text(schedule_local, 40),
            _json_text(chosen_disclosures),
            _json_text(chosen_media),
            approval_row["approval_id"],
            approval_row["content_hash"],
            _json_text(validation),
            state,
            key,
            _json_text(detail),
            stamp,
            stamp,
        ),
    )
    audit.record(
        conn,
        "publishing.publication.planned",
        actor=_text(actor, 60) or "owner",
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "campaign_id": str(campaign_id),
            "platform": name,
            "content_item_id": item_id,
            "content_version": version,
            "approval_id": approval_row["approval_id"],
            "idempotency_key": key,
            "state": state,
            "valid": validation["valid"],
            "errors": validation["errors"],
        },
    )
    return {
        "created": True,
        "publication": get_publication(conn, publication_id) or {},
        "validation": validation,
    }


def validate_publication(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Re-run every check against the live database and update the validation status."""
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    stamp = utc_now()
    try:
        approval_row = _live_approval(conn, record["campaign_id"])
        approval_error = ""
    except PublishingError as exc:
        approval_row = {}
        approval_error = str(exc)
    if approval_row:
        validation = _validation(
            conn,
            approval_row=approval_row,
            frozen=approval_row["frozen"],
            platform=record["platform"],
            content_item_id=record["content_item_id"],
            content_version=record["content_version"],
            disclosures=list(record["disclosures"]),
            media_refs=list(record["media_refs"]),
            schedule_utc=record["schedule_at"],
            schedule_tz=record["schedule_tz"],
        )
        fields: dict[str, Any] = {
            "validation_json": _json_text(validation),
            "approval_id": approval_row["approval_id"],
            "approval_hash": approval_row["content_hash"],
        }
    else:
        validation = {
            "valid": False,
            "errors": [approval_error],
            "warnings": [],
            "checks": [
                {
                    "id": "approval_valid",
                    "ok": False,
                    "level": "error",
                    "detail": approval_error,
                }
            ],
            "checked_at": stamp,
        }
        fields = {"validation_json": _json_text(validation)}
    current_state = record["state"]
    if current_state in ("published", "cancelled", "publishing"):
        new_state = current_state
    elif validation["valid"] and current_state == "scheduled":
        # Re-validating a scheduled publication must not silently unschedule it.
        new_state = "scheduled"
    else:
        new_state = "ready" if validation["valid"] else "needs_correction"
        fields["state"] = new_state
    _update_record(conn, publication_id, fields, stamp=stamp)
    audit.record(
        conn,
        "publishing.publication.validated",
        actor=_text(actor, 60) or "owner",
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "valid": validation["valid"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            "state": new_state,
        },
    )
    return {
        "publication": get_publication(conn, publication_id) or {},
        "validation": validation,
        "valid": bool(validation["valid"]),
    }


def schedule_publication(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    schedule_at: str = "",
    schedule_tz: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Give a validated publication a time (UTC + IANA timezone) and schedule it."""
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    if record["state"] in ("published", "cancelled", "publishing"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']}; only a ready or scheduled "
            "publication can be scheduled",
            code="invalid_state",
        )
    # The live approval is checked before the state so an invalidated approval is reported
    # as approval_required (with recovery text), not as a generic state refusal.
    approval_row = _live_approval(conn, record["campaign_id"])
    if record["state"] not in ("ready", "scheduled"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']}; only a ready or scheduled "
            "publication can be scheduled",
            code="invalid_state",
        )
    frozen = approval_row["frozen"]
    local_text = _text(schedule_at, 40) or record["schedule_local"] or str(frozen.get("schedule_at") or "")
    if not local_text:
        raise PublishingError(
            "a publication needs a scheduled time: pass schedule_at such as 2026-12-17T09:30",
            code="validation",
        )
    tz_text = _schedule_timezone(record, frozen, _text(schedule_tz, 64))
    if not tz_text:
        raise PublishingError(
            "a naive scheduled time needs a timezone: pass schedule_tz such as Asia/Kolkata",
            code="validation",
        )
    schedule_utc = to_utc(local_text, tz_text)
    if not schedule_tz and str(frozen.get("schedule_tz") or "").strip():
        tz_text = str(frozen.get("schedule_tz")).strip()
    validation = _validation(
        conn,
        approval_row=approval_row,
        frozen=frozen,
        platform=record["platform"],
        content_item_id=record["content_item_id"],
        content_version=record["content_version"],
        disclosures=list(record["disclosures"]),
        media_refs=list(record["media_refs"]),
        schedule_utc=schedule_utc,
        schedule_tz=tz_text,
    )
    stamp = utc_now()
    if not validation["valid"]:
        _update_record(
            conn,
            publication_id,
            {"validation_json": _json_text(validation), "state": "needs_correction"},
            stamp=stamp,
        )
        raise PublishingError(
            "the publication did not pass validation: " + "; ".join(validation["errors"]),
            code="needs_correction",
            errors=validation["errors"],
        )
    detail = dict(record["detail"])
    detail["scheduled_by"] = _text(actor, 60) or "owner"
    detail["scheduled_at_record"] = stamp
    _update_record(
        conn,
        publication_id,
        {
            "validation_json": _json_text(validation),
            "approval_id": approval_row["approval_id"],
            "approval_hash": approval_row["content_hash"],
            "schedule_at": schedule_utc,
            "schedule_tz": tz_text,
            "schedule_local": _text(local_text, 40),
            "state": "scheduled",
            "detail_json": _json_text(detail),
        },
        stamp=stamp,
    )
    campaign = campaigns.get_campaign(conn, record["campaign_id"])
    if campaign is not None:
        if campaign["state"] == "APPROVED":
            _campaign_move(
                conn,
                record["campaign_id"],
                "SCHEDULED",
                actor=_text(actor, 60) or "owner",
                reason="publication scheduled",
                detail={
                    "publication_id": publication_id,
                    "platform": record["platform"],
                    "schedule_at": schedule_utc,
                    "schedule_tz": tz_text,
                },
            )
        elif campaign["state"] not in ("SCHEDULED", "PUBLISHING", "PUBLISHED", "ANALYTICS_COLLECTION", "COMPLETED"):
            raise PublishingError(
                f"campaign {record['campaign_id']} is {campaign['state']}; a publication can "
                "only be scheduled while its campaign is approved or scheduled",
                code="invalid_state",
            )
    audit.record(
        conn,
        "publishing.publication.scheduled",
        actor=_text(actor, 60) or "owner",
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "campaign_id": record["campaign_id"],
            "platform": record["platform"],
            "schedule_at": schedule_utc,
            "schedule_tz": tz_text,
            "schedule_local": local_text,
        },
    )
    return get_publication(conn, publication_id) or {}


def cancel_publication(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    actor: str = "owner",
    reason: str = "",
) -> dict[str, Any]:
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    clean_reason = _text(reason, 500)
    if not clean_reason:
        raise PublishingError("cancelling a publication needs a reason", code="validation")
    if record["state"] not in ("ready", "scheduled", "failed", "needs_correction"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']} and cannot be cancelled",
            code="invalid_state",
        )
    stamp = utc_now()
    detail = dict(record["detail"])
    detail["cancelled"] = {"actor": _text(actor, 60) or "owner", "reason": clean_reason, "at": stamp}
    _update_record(
        conn,
        publication_id,
        {"state": "cancelled", "detail_json": _json_text(detail)},
        stamp=stamp,
    )
    audit.record(
        conn,
        "publishing.publication.cancelled",
        actor=_text(actor, 60) or "owner",
        entity_type="publication",
        entity_id=publication_id,
        detail={"platform": record["platform"], "reason": clean_reason},
    )
    return get_publication(conn, publication_id) or {}


# -- scheduler ---------------------------------------------------------------


def due_publications(
    conn: sqlite3.Connection, *, now: Any = "", limit: int = 50
) -> list[dict[str, Any]]:
    """"Scheduled publications whose time has come (``schedule_at <= now``, soonest first)."""
    stamp = _now(now)
    rows = conn.execute(
        "SELECT * FROM publication_records WHERE state = 'scheduled' AND schedule_at <> ''"
        " AND schedule_at <= ? ORDER BY schedule_at ASC, rowid ASC LIMIT ?",
        (stamp, max(1, min(int(limit or 50), 200))),
    ).fetchall()
    return [_record_dict(row) for row in rows]


def _job_for(conn: sqlite3.Connection, publication_id: str) -> str:
    return deterministic_id("jobpub", publication_id)


def run_scheduler(
    conn: sqlite3.Connection,
    *,
    now: Any = "",
    actor: str = "system",
    settings: Any = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Enqueue dispatch jobs for due publications. Never sends anything itself.

    Stops entirely on the master pause. A per-platform hold, a missing automatic
    opt-in, a capability that is not ``connected`` or a failed re-validation each
    skip the publication with a named reason; nothing is enqueued for it.
    """
    stamp = _now(now)
    master = _control(conn, MASTER)
    if master["paused"]:
        return {
            "paused": True,
            "platform_paused": False,
            "checked": 0,
            "due": 0,
            "enqueued": [],
            "already_queued": [],
            "skipped": [],
            "reason": master["reason"],
            "summary": "master pause is on: no publication was enqueued and no platform was contacted",
            "now": stamp,
        }
    due = due_publications(conn, now=stamp, limit=limit)
    store = JobStore(conn)
    enqueued: list[dict[str, Any]] = []
    already: list[str] = []
    skipped: list[dict[str, Any]] = []
    for record in due:
        pub_id = record["publication_id"]
        platform = record["platform"]
        gate = check_gate(conn, platform)
        if not gate["allowed"]:
            skipped.append({"publication_id": pub_id, "reason": gate["why"], "kind": "platform_paused"})
            continue
        if not gate["automatic"]:
            skipped.append(
                {
                    "publication_id": pub_id,
                    "kind": "not_opted_in",
                    "reason": (
                        f"automatic publishing is not opted in for {platform}; the owner must "
                        "dispatch it or opt the channel in with confirm + reason"
                    ),
                }
            )
            continue
        job_id = _job_for(conn, pub_id)
        existing_job = store.get(job_id)
        if existing_job is not None and existing_job.get("status") in ("queued", "running", "deferred"):
            already.append(pub_id)
            continue
        try:
            validated = validate_publication(conn, pub_id, actor=actor)
        except PublishingError as exc:
            skipped.append(
                {"publication_id": pub_id, "kind": "invalid", "reason": str(exc)}
            )
            continue
        if not validated["valid"]:
            skipped.append(
                {
                    "publication_id": pub_id,
                    "kind": "needs_correction",
                    "reason": "; ".join(validated["validation"]["errors"]),
                }
            )
            continue
        capability = evaluate_capability(conn, platform, account_id=record["account_id"], probe=True)
        if capability["status"] != "connected":
            skipped.append(
                {
                    "publication_id": pub_id,
                    "kind": "channel_not_connected",
                    "reason": (
                        f"channel is {capability['status_label']}: "
                        + "; ".join(capability["reasons"])
                    ),
                }
            )
            continue
        job = store.create(
            PUBLISH_JOB_KIND,
            f"Publish {pub_id} to {platform}",
            job_id=job_id,
            payload={
                "publication_id": pub_id,
                "platform": platform,
                "idempotency_key": record["idempotency_key"],
            },
            run_after=stamp,
            now=stamp,
        )
        detail = dict(record["detail"])
        detail["job_id"] = job_id
        detail["enqueued_at"] = stamp
        _update_record(conn, pub_id, {"detail_json": _json_text(detail)}, stamp=stamp)
        audit.record(
            conn,
            "publishing.publication.enqueued",
            actor=_text(actor, 60) or "system",
            entity_type="publication",
            entity_id=pub_id,
            detail={
                "platform": platform,
                "job_id": job_id,
                "schedule_at": record["schedule_at"],
                "trigger": "scheduler",
            },
        )
        enqueued.append({"publication_id": pub_id, "job_id": job_id, "platform": platform})
    return {
        "paused": False,
        "platform_paused": False,
        "checked": len(due),
        "due": len(due),
        "enqueued": enqueued,
        "already_queued": already,
        "skipped": skipped,
        "reason": "",
        "summary": (
            f"enqueued {len(enqueued)} of {len(due)} due publication(s); "
            f"{len(already)} already queued; {len(skipped)} skipped"
        ),
        "now": stamp,
    }


# -- dispatch ----------------------------------------------------------------


def _campaign_move(
    conn: sqlite3.Connection,
    campaign_id: str,
    target: str,
    *,
    actor: str,
    reason: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Best-effort legal campaign transition; returns None when the edge is not allowed."""
    current = campaigns.get_campaign(conn, campaign_id)
    if current is None or not campaigns.can_transition(current["state"], target):
        return None
    try:
        return campaigns.transition_campaign(
            conn, campaign_id, target, actor=actor, reason=reason, detail=detail
        )
    except campaigns.TransitionError:
        return None


def _campaign_to_publishing(
    conn: sqlite3.Connection, campaign_id: str, *, actor: str, publication_id: str, platform: str
) -> None:
    current = campaigns.get_campaign(conn, campaign_id)
    if current is None:
        return
    detail = {"publication_id": publication_id, "platform": platform}
    if current["state"] == "APPROVED":
        _campaign_move(
            conn, campaign_id, "SCHEDULED", actor=actor,
            reason="publication dispatched", detail=detail,
        )
        current = campaigns.get_campaign(conn, campaign_id)
    if current is not None and current["state"] == "SCHEDULED":
        _campaign_move(
            conn, campaign_id, "PUBLISHING", actor=actor,
            reason="publication dispatch started", detail=detail,
        )


def _campaign_to_published(
    conn: sqlite3.Connection, campaign_id: str, *, actor: str, publication_id: str, platform: str
) -> None:
    detail = {"publication_id": publication_id, "platform": platform}
    current = campaigns.get_campaign(conn, campaign_id)
    if current is None:
        return
    # Walk the legal edges so a manual or immediate publish lands the campaign in PUBLISHED.
    for _ in range(4):
        current = campaigns.get_campaign(conn, campaign_id)
        if current is None or current["state"] == "PUBLISHED":
            return
        step = {
            "APPROVED": "SCHEDULED",
            "SCHEDULED": "PUBLISHING",
            "PUBLISHING": "PUBLISHED",
        }.get(current["state"])
        if step is None:
            return
        _campaign_move(
            conn, campaign_id, step, actor=actor,
            reason="publication published", detail=detail,
        )


def _payload_for(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    """The package handed to an adapter. Built from the frozen approval, never live edits."""
    active = approval.active_approval(conn, record["campaign_id"])
    frozen = active["frozen"] if active is not None else {}
    entry = _frozen_entry(frozen, record["content_item_id"]) or {}
    media: list[dict[str, Any]] = []
    for ref in record["media_refs"]:
        asset_id, _raw = _ref_label(ref)
        asset = media_library.get_asset(conn, asset_id) if asset_id else None
        if asset is not None:
            media.append(
                {
                    "asset_id": asset_id,
                    "role": str(asset.get("role") or ""),
                    "kind": str(asset.get("kind") or ""),
                    "path": str(asset.get("path") or ""),
                    "licence": str(asset.get("licence") or ""),
                    "attribution": str(asset.get("attribution") or ""),
                    "rights_reviewed": bool(asset.get("rights_reviewed")),
                }
            )
    return {
        "publication_id": record["publication_id"],
        "idempotency_key": record["idempotency_key"],
        "campaign_id": record["campaign_id"],
        "platform": record["platform"],
        "account_id": record["account_id"],
        "title": record["title"],
        "headline": str(entry.get("headline") or record["title"]),
        "lead": str(entry.get("lead") or ""),
        "what_happened": str(entry.get("what_happened") or ""),
        "body": str(entry.get("body") or ""),
        "why_it_matters": str(entry.get("why_it_matters") or ""),
        "key_points": list(entry.get("key_points") or []),
        "caveats": list(entry.get("caveats") or []),
        "disclosures": list(record["disclosures"]),
        "media": media,
        "content_item_id": record["content_item_id"],
        "content_version": record["content_version"],
        "approval_id": record["approval_id"],
        "content_hash": record["approval_hash"],
    }


def _adapter_check(adapter: Any, record: dict[str, Any]) -> dict[str, Any]:
    check_fn = getattr(adapter, "check", None)
    if not callable(check_fn):
        return {"found": False, "error": "the adapter cannot look up publication status"}
    try:
        answer = check_fn(
            idempotency_key=record["idempotency_key"],
            external_id=record["external_id"],
        )
    except Exception as exc:  # noqa: BLE001 - an unknown answer must never become a resend
        return {"found": False, "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(answer, dict):
        return {"found": False, "error": "the adapter returned an unreadable status answer"}
    return answer


def _publish_fields(record: dict[str, Any], result: dict[str, Any], *, stamp: str) -> dict[str, Any]:
    return {
        "state": "published",
        "external_id": _text(result.get("external_id"), 200),
        "url": _text(result.get("url"), 500),
        "published_at": stamp,
        "error": "",
        "recovery": "",
    }


def dispatch_publication(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    actor: str = "system",
    adapter: Any = None,
    now: Any = "",
    settings: Any = None,
) -> dict[str, Any]:
    """Send one publication through its adapter, reconciling before any retry.

    Returns ``{"outcome", "sent", "why", "publication"}`` where outcome is one of
    ``published``, ``reconciled``, ``already_published``, ``blocked``, ``paused``,
    ``unavailable``, ``failed``, ``timeout_unresolved``, ``check_failed`` or
    ``rate_limited``.
    """
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    stamp = _now(now)
    who = _text(actor, 60) or "system"
    platform = record["platform"]

    if record["state"] == "published":
        return {
            "outcome": "already_published",
            "sent": False,
            "why": "this publication is already recorded as published",
            "publication": record,
        }
    if record["state"] == "cancelled":
        raise PublishingError(
            "a cancelled publication cannot be dispatched", code="invalid_state"
        )
    if record["state"] == "needs_correction":
        reasons = record["validation"].get("errors") or ["re-run validation"]
        return {
            "outcome": "blocked",
            "sent": False,
            "why": "the publication needs correction: " + "; ".join(str(r) for r in reasons),
            "publication": record,
        }

    # 1. The frozen approval must still be valid and be the one this publication was planned on.
    verdict = approval.verify_approval(conn, record["campaign_id"])
    hash_matches = bool(
        verdict["valid"]
        and (
            not record["approval_hash"]
            or verdict.get("stored_hash") == record["approval_hash"]
        )
    )
    if not hash_matches:
        why = verdict.get("reason") or "the approval no longer matches the content"
        if verdict["valid"]:
            why = "the active approval's content hash differs from the one this publication was planned on"
        validation = dict(record["validation"])
        validation["valid"] = False
        validation.setdefault("errors", [])
        validation["errors"] = ["approval is no longer valid: " + why]
        validation["checked_at"] = stamp
        _update_record(
            conn,
            publication_id,
            {
                "state": "needs_correction",
                "error": "approval is no longer valid: " + why,
                "recovery": RECOVERY_APPROVAL,
                "validation_json": _json_text(validation),
            },
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.blocked",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={"platform": platform, "reason": why},
        )
        return {
            "outcome": "blocked",
            "sent": False,
            "why": "approval is no longer valid: " + why,
            "publication": get_publication(conn, publication_id) or {},
        }
    if verdict.get("approval_id") and verdict["approval_id"] != record["approval_id"]:
        # Re-approved with byte-identical content: point the record at the active approval.
        _update_record(
            conn,
            publication_id,
            {"approval_id": str(verdict["approval_id"]), "approval_hash": str(verdict["stored_hash"])},
            stamp=stamp,
        )
        record = get_publication(conn, publication_id) or record

    # 2. Owner controls: the master pause or a per-platform hold stops everything outbound.
    gate = check_gate(conn, platform)
    if not gate["allowed"]:
        return {
            "outcome": "paused",
            "sent": False,
            "why": gate["why"],
            "publication": record,
        }

    # 3. The channel must be connected (real checks) and have an adapter.
    resolved = adapter if adapter is not None else get_adapter(platform)
    capability = evaluate_capability(
        conn, platform, account_id=record["account_id"], adapter=resolved, probe=True
    )
    if resolved is None or capability["status"] != "connected":
        status = capability["status"] if resolved is not None else "publishing_unavailable"
        why = (
            f"channel is {STATUS_LABELS.get(status, status)}: "
            + "; ".join(capability["reasons"] or [PLATFORM_CATALOG[platform]["adapter_note"]])
        )
        return {
            "outcome": "unavailable",
            "sent": False,
            "why": why,
            "manual_fallback": True,
            "publication": record,
        }
    if capability["account_id"] and capability["account_id"] != record["account_id"]:
        _update_record(conn, publication_id, {"account_id": capability["account_id"]}, stamp=stamp)
        record = get_publication(conn, publication_id) or record

    # 3b. R8 connector layer (FR-051, FR-058): when a channel has connector rows, only
    # its single active publisher may send, its status must be connected, and a provider
    # rate limit holds the send until the retry-after time. Channels without connector
    # rows keep the legacy behaviour above unchanged.
    from lexbrief import connectors as _connectors

    connector_channel = platform in _connectors.CONNECTOR_CHANNELS
    connector_gate: dict[str, Any] = {
        "applies": False,
        "allowed": True,
        "outcome": "",
        "why": "",
        "connector_id": "",
        "retry_after_until": "",
    }
    if connector_channel:
        connector_gate = _connectors.dispatch_gate(conn, platform, now=stamp)
    if connector_gate["applies"] and not connector_gate["allowed"]:
        gate_why = str(connector_gate["why"])
        if connector_gate["outcome"] == "rate_limited":
            until = str(connector_gate["retry_after_until"])
            gate_fields: dict[str, Any] = {
                "state": "scheduled" if record["schedule_at"] else "ready",
                "error": gate_why,
                "recovery": RECOVERY_RATE_LIMITED,
            }
            if record["schedule_at"] and until:
                gate_fields["schedule_at"] = until
            _update_record(conn, publication_id, gate_fields, stamp=stamp)
            audit.record(
                conn,
                "publishing.publication.rate_limited",
                actor=who,
                entity_type="publication",
                entity_id=publication_id,
                detail={
                    "platform": platform,
                    "connector_id": connector_gate["connector_id"],
                    "retry_after_until": until,
                    "stage": "gate",
                },
            )
            return {
                "outcome": "rate_limited",
                "sent": False,
                "why": gate_why,
                "retry_after_until": until,
                "publication": get_publication(conn, publication_id) or {},
            }
        return {
            "outcome": "unavailable",
            "sent": False,
            "why": gate_why,
            "manual_fallback": True,
            "publication": record,
        }

    # 4. Never blind-retry: if this record was attempted before, ask the platform first.
    if record["attempts"] > 0:
        probe = _adapter_check(resolved, record)
        if probe.get("error"):
            message = (
                "an earlier attempt may have reached the platform, and the status lookup "
                f"failed: {probe['error']}. Nothing was resent."
            )
            _update_record(
                conn,
                publication_id,
                {
                    "state": "failed" if record["state"] == "publishing" else record["state"],
                    "error": message,
                    "recovery": RECOVERY_TIMEOUT,
                    "verify_detail": f"status lookup failed at {stamp}: {probe['error']}",
                },
                stamp=stamp,
            )
            audit.record(
                conn,
                "publishing.publication.reconcile_failed",
                actor=who,
                entity_type="publication",
                entity_id=publication_id,
                detail={"platform": platform, "error": str(probe["error"]), "attempts": record["attempts"]},
            )
            return {
                "outcome": "check_failed",
                "sent": False,
                "why": message,
                "publication": get_publication(conn, publication_id) or {},
            }
        if probe.get("found"):
            external_id = _text(probe.get("external_id"), 200)
            if external_id:
                fields = {
                    "state": "published",
                    "external_id": external_id,
                    "url": _text(probe.get("url"), 500) or record["url"],
                    "published_at": record["published_at"] or stamp,
                    "verified": 1,
                    "verify_detail": (
                        f"status lookup at {stamp} found the publication on {platform} "
                        f"after an earlier attempt (id {external_id})"
                    ),
                    "error": "",
                    "recovery": "",
                }
                _update_record(conn, publication_id, fields, stamp=stamp)
                audit.record(
                    conn,
                    "publishing.publication.reconciled",
                    actor=who,
                    entity_type="publication",
                    entity_id=publication_id,
                    detail={
                        "platform": platform,
                        "external_id": external_id,
                        "url": fields["url"],
                        "attempts_before": record["attempts"],
                    },
                )
                _campaign_to_published(
                    conn, record["campaign_id"], actor=who,
                    publication_id=publication_id, platform=platform,
                )
                return {
                    "outcome": "reconciled",
                    "sent": False,
                    "why": "the platform status lookup found the earlier attempt; no second send was made",
                    "publication": get_publication(conn, publication_id) or {},
                }
            why = "the status lookup reported a record without a publication id; nothing was resent"
            _update_record(
                conn,
                publication_id,
                {"state": "failed", "error": why, "recovery": RECOVERY_TIMEOUT},
                stamp=stamp,
            )
            return {
                "outcome": "check_failed",
                "sent": False,
                "why": why,
                "publication": get_publication(conn, publication_id) or {},
            }
        # Lookup says the earlier attempt is not on the platform: a retry is now safe.

    # 5. Record the attempt before the call, so a crash mid-send leaves a truthful row.
    attempt = int(record["attempts"]) + 1
    _update_record(
        conn,
        publication_id,
        {
            "state": "publishing",
            "attempts": attempt,
            "last_attempt_at": stamp,
            "error": "",
            "recovery": "",
        },
        stamp=stamp,
    )
    audit.record(
        conn,
        "publishing.publication.attempt",
        actor=who,
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "platform": platform,
            "attempt": attempt,
            "idempotency_key": record["idempotency_key"],
            "account_id": capability["account_id"],
        },
    )
    _campaign_to_publishing(
        conn, record["campaign_id"], actor=who, publication_id=publication_id, platform=platform
    )
    record = get_publication(conn, publication_id) or record

    # 6. Send.
    payload = _payload_for(conn, record)
    try:
        result = resolved.publish(payload)
    except Exception as exc:  # noqa: BLE001 - an exception is an unknown outcome, not a retry
        result = {"outcome": "error", "detail": f"{type(exc).__name__}: {exc}"}
    if not isinstance(result, dict):
        result = {"outcome": "error", "detail": "the adapter returned an unreadable answer"}
    outcome = str(result.get("outcome") or "").strip().lower()

    if outcome == "accepted":
        external_id = _text(result.get("external_id"), 200)
        if not external_id:
            message = "the platform answered without a publication id; nothing was recorded as published"
            _update_record(
                conn,
                publication_id,
                {
                    "state": "failed",
                    "error": message,
                    "recovery": RECOVERY_NO_ID,
                    "verify_detail": f"attempt {attempt} at {stamp} got no publication id",
                },
                stamp=stamp,
            )
            audit.record(
                conn,
                "publishing.publication.failed",
                actor=who,
                entity_type="publication",
                entity_id=publication_id,
                detail={"platform": platform, "attempt": attempt, "error": message},
            )
            return {
                "outcome": "failed",
                "sent": True,
                "why": message,
                "publication": get_publication(conn, publication_id) or {},
            }
        fields = {
            "state": "published",
            "external_id": external_id,
            "url": _text(result.get("url"), 500),
            "published_at": stamp,
            "verified": 1,
            "verify_detail": (
                f"the platform's accept response at {stamp} returned publication id {external_id}"
            ),
            "error": "",
            "recovery": "",
        }
        _update_record(conn, publication_id, fields, stamp=stamp)
        audit.record(
            conn,
            "publishing.publication.published",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={
                "platform": platform,
                "attempt": attempt,
                "external_id": external_id,
                "url": fields["url"],
            },
        )
        _campaign_to_published(
            conn, record["campaign_id"], actor=who, publication_id=publication_id, platform=platform
        )
        return {
            "outcome": "published",
            "sent": True,
            "why": "",
            "publication": get_publication(conn, publication_id) or {},
        }

    if outcome in ("timeout", "server_error", "error"):
        detail_text = _text(result.get("detail"), 300) or outcome
        # The outcome is unknown: reconcile once against the platform before recording a failure.
        probe = _adapter_check(resolved, record)
        if not probe.get("error") and probe.get("found"):
            external_id = _text(probe.get("external_id"), 200)
            if external_id:
                fields = {
                    "state": "published",
                    "external_id": external_id,
                    "url": _text(probe.get("url"), 500),
                    "published_at": stamp,
                    "verified": 1,
                    "verify_detail": (
                        f"attempt {attempt} at {stamp} ended with {outcome} ({detail_text}); "
                        f"status lookup found the publication (id {external_id})"
                    ),
                    "error": "",
                    "recovery": "",
                }
                _update_record(conn, publication_id, fields, stamp=stamp)
                audit.record(
                    conn,
                    "publishing.publication.reconciled",
                    actor=who,
                    entity_type="publication",
                    entity_id=publication_id,
                    detail={
                        "platform": platform,
                        "attempt": attempt,
                        "external_id": external_id,
                        "after": outcome,
                        "detail": detail_text,
                    },
                )
                _campaign_to_published(
                    conn, record["campaign_id"], actor=who,
                    publication_id=publication_id, platform=platform,
                )
                return {
                    "outcome": "reconciled",
                    "sent": True,
                    "why": (
                        f"attempt {attempt} ended with {outcome}; the status lookup found "
                        "the publication, so no retry was made"
                    ),
                    "publication": get_publication(conn, publication_id) or {},
                }
        if probe.get("error"):
            lookup_note = f"status lookup failed: {probe['error']}"
            result_outcome = "check_failed"
            verify_detail = f"attempt {attempt} at {stamp} ended with {outcome}; {lookup_note}"
        else:
            lookup_note = "status lookup found nothing on the platform"
            result_outcome = "timeout_unresolved"
            verify_detail = f"attempt {attempt} at {stamp} ended with {outcome}; {lookup_note}"
        message = (
            f"attempt {attempt} ended with {outcome} ({detail_text}); "
            "the platform did not confirm the post, and no retry was attempted"
        )
        _update_record(
            conn,
            publication_id,
            {
                "state": "failed",
                "error": message,
                "recovery": RECOVERY_TIMEOUT,
                "verify_detail": verify_detail,
            },
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.failed",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={
                "platform": platform,
                "attempt": attempt,
                "outcome": outcome,
                "detail": detail_text,
                "reconciliation": lookup_note,
            },
        )
        return {
            "outcome": result_outcome,
            "sent": True,
            "why": message,
            "publication": get_publication(conn, publication_id) or {},
        }

    if outcome == "rejected":
        detail_text = _text(result.get("detail"), 300) or "no detail was given"
        message = f"the platform rejected the publication: {detail_text}"
        _update_record(
            conn,
            publication_id,
            {
                "state": "failed",
                "error": message,
                "recovery": RECOVERY_REJECTED,
                "verify_detail": f"attempt {attempt} at {stamp} was rejected: {detail_text}",
            },
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.failed",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={
                "platform": platform,
                "attempt": attempt,
                "outcome": "rejected",
                "detail": detail_text,
            },
        )
        return {
            "outcome": "failed",
            "sent": True,
            "why": message,
            "publication": get_publication(conn, publication_id) or {},
        }

    if outcome == "rate_limited":
        detail_text = _text(result.get("detail"), 300) or "the platform asked to retry later"
        try:
            retry_after = int(result.get("retry_after") or 60)
        except (TypeError, ValueError):
            retry_after = 60
        if retry_after < 1:
            retry_after = 60
        until = (
            _parse_moment(stamp) + timedelta(seconds=retry_after)
        ).astimezone(timezone.utc).isoformat(timespec="seconds")
        connector = (
            _connectors.active_publisher(conn, platform) if connector_channel else None
        )
        if connector is not None:
            try:
                _connectors.record_rate_limit(
                    conn, connector["connector_id"], retry_after, detail=detail_text, now=stamp
                )
            except Exception:  # noqa: BLE001 - the publication row still records the hold
                pass
        message = (
            f"the platform rate-limited the publication (HTTP 429): {detail_text}; "
            f"held until {until} and not resent before then"
        )
        rate_fields: dict[str, Any] = {
            "state": "scheduled" if record["schedule_at"] else "ready",
            "error": message,
            "recovery": RECOVERY_RATE_LIMITED,
            "verify_detail": f"attempt {attempt} at {stamp} was rate-limited for {retry_after}s",
        }
        if record["schedule_at"]:
            rate_fields["schedule_at"] = until
        _update_record(conn, publication_id, rate_fields, stamp=stamp)
        audit.record(
            conn,
            "publishing.publication.rate_limited",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={
                "platform": platform,
                "attempt": attempt,
                "retry_after_seconds": retry_after,
                "retry_after_until": until,
                "detail": detail_text,
            },
        )
        return {
            "outcome": "rate_limited",
            "sent": True,
            "why": message,
            "retry_after_seconds": retry_after,
            "retry_after_until": until,
            "publication": get_publication(conn, publication_id) or {},
        }

    if outcome == "token_revoked":
        detail_text = _text(result.get("detail"), 300) or "the platform rejected the credential"
        connector = (
            _connectors.active_publisher(conn, platform) if connector_channel else None
        )
        if connector is not None:
            try:
                _connectors.revoke_connector(
                    conn,
                    connector["connector_id"],
                    actor=who,
                    reason=f"provider answered 401 during dispatch at {stamp}: {detail_text}",
                    now=stamp,
                )
            except Exception:  # noqa: BLE001 - the publication row still records the failure
                pass
        message = (
            f"the platform rejected the credential (HTTP 401): {detail_text}; "
            "reconnect the connector and re-verify before dispatching again"
        )
        _update_record(
            conn,
            publication_id,
            {
                "state": "failed",
                "error": message,
                "recovery": RECOVERY_TOKEN_REVOKED,
                "verify_detail": f"attempt {attempt} at {stamp} was refused with a revoked token",
            },
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.token_revoked",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={
                "platform": platform,
                "attempt": attempt,
                "outcome": "token_revoked",
                "detail": detail_text,
                "connector_id": connector["connector_id"] if connector else "",
            },
        )
        return {
            "outcome": "failed",
            "sent": True,
            "why": message,
            "token_revoked": True,
            "publication": get_publication(conn, publication_id) or {},
        }

    message = f"the adapter returned an unrecognised outcome {outcome or '(empty)'!r}; nothing was recorded as published"
    _update_record(
        conn,
        publication_id,
        {
            "state": "failed",
            "error": message,
            "recovery": RECOVERY_TIMEOUT,
            "verify_detail": f"attempt {attempt} at {stamp}: unrecognised adapter outcome",
        },
        stamp=stamp,
    )
    audit.record(
        conn,
        "publishing.publication.failed",
        actor=who,
        entity_type="publication",
        entity_id=publication_id,
        detail={"platform": platform, "attempt": attempt, "error": message},
    )
    return {
        "outcome": "failed",
        "sent": True,
        "why": message,
        "publication": get_publication(conn, publication_id) or {},
    }


# -- queue integration -------------------------------------------------------


def enqueue_dispatch(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    actor: str = "owner",
    run_after: str = "",
    now: Any = "",
    settings: Any = None,
) -> dict[str, Any]:
    """Queue one publication for the publish worker (owner's "publish now" action).

    Idempotent: the job id is derived from the publication id, and a job already
    queued, running or deferred is returned as it is. The master pause and any
    per-platform hold refuse the enqueue — a manual press is not an exception.
    """
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    if record["state"] not in ("ready", "scheduled", "failed"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']} and cannot be dispatched",
            code="invalid_state",
        )
    gate = check_gate(conn, record["platform"])
    if not gate["allowed"]:
        raise PublishingError(gate["why"], code="paused")
    stamp = _now(now)
    if record["state"] in ("ready", "scheduled"):
        checked = validate_publication(conn, publication_id, actor=actor)
        if not checked["valid"]:
            raise PublishingError(
                "the publication did not pass validation: "
                + "; ".join(checked["validation"]["errors"]),
                code="needs_correction",
                errors=checked["validation"]["errors"],
            )
    else:
        verdict = approval.verify_approval(conn, record["campaign_id"])
        if not verdict["valid"] or (
            record["approval_hash"] and verdict.get("stored_hash") != record["approval_hash"]
        ):
            raise PublishingError(
                "approval is no longer valid: " + (verdict.get("reason") or "hash changed"),
                code="approval_required",
            )
    job_id = _job_for(conn, publication_id)
    store = JobStore(conn)
    existing = store.get(job_id)
    if existing is not None and existing.get("status") in ("queued", "running", "deferred"):
        return {
            "created": False,
            "job": existing,
            "publication": get_publication(conn, publication_id) or {},
            "message": "a dispatch job for this publication is already queued",
        }
    job = store.create(
        PUBLISH_JOB_KIND,
        f"Publish {publication_id} to {record['platform']}",
        job_id=job_id,
        payload={
            "publication_id": publication_id,
            "platform": record["platform"],
            "idempotency_key": record["idempotency_key"],
        },
        run_after=stamp if not run_after else run_after,
        now=stamp,
    )
    detail = dict(record["detail"])
    detail["job_id"] = job_id
    detail["enqueued_at"] = stamp
    _update_record(conn, publication_id, {"detail_json": _json_text(detail)}, stamp=stamp)
    audit.record(
        conn,
        "publishing.publication.enqueued",
        actor=_text(actor, 60) or "owner",
        entity_type="publication",
        entity_id=publication_id,
        detail={"platform": record["platform"], "job_id": job_id, "trigger": "manual"},
    )
    return {
        "created": True,
        "job": job,
        "publication": get_publication(conn, publication_id) or {},
        "message": "dispatch queued",
    }


def run_dispatch_job(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: Any = None,
    adapter: Any = None,
    actor: str = "system",
    now: Any = "",
) -> dict[str, Any]:
    """Execute one ``publish.dispatch`` job against the shared jobs queue."""
    store = JobStore(conn)
    job_id = str(job.get("job_id") or "")
    payload = dict(job.get("payload") or {})
    publication_id = str(payload.get("publication_id") or "")
    stamp = _now(now)
    store.start(job_id, worker=PUBLISH_WORKER, now=stamp)
    if not publication_id:
        finished = store.finish(
            job_id, "error", error="job payload has no publication_id", now=stamp
        )
        return {"job": finished, "outcome": "error", "why": "job payload has no publication_id"}
    try:
        result = dispatch_publication(
            conn,
            publication_id,
            actor=actor,
            adapter=adapter,
            now=stamp,
            settings=settings,
        )
    except PublishingError as exc:
        finished = store.finish(
            job_id, "error", error=str(exc), message=str(exc), now=stamp
        )
        return {
            "job": finished,
            "outcome": "error",
            "why": str(exc),
            "publication": get_publication(conn, publication_id),
        }
    outcome = result["outcome"]
    publication = result["publication"]
    if outcome in ("published", "reconciled", "already_published"):
        finished = store.finish(
            job_id,
            "ok",
            result={
                "publication_id": publication_id,
                "outcome": outcome,
                "state": publication.get("state", ""),
                "external_id": publication.get("external_id", ""),
                "url": publication.get("url", ""),
            },
            message=outcome,
            now=stamp,
        )
    elif outcome == "paused":
        store.defer(
            job_id,
            reason=result.get("why") or "publishing is paused",
            retry_in_minutes=DEFAULT_PAUSED_RETRY_MINUTES,
        )
        finished = store.get(job_id)
    else:
        finished = store.finish(
            job_id,
            "error",
            error=result.get("why") or f"dispatch ended as {outcome}",
            message=outcome,
            result={
                "publication_id": publication_id,
                "outcome": outcome,
                "state": publication.get("state", ""),
            },
            now=stamp,
        )
    return {
        "job": finished,
        "outcome": outcome,
        "why": result.get("why") or "",
        "publication": publication,
    }


def run_publish_queue(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    adapter: Any = None,
    actor: str = "system",
    now: Any = "",
    limit: int = 20,
) -> dict[str, Any]:
    """Drain due ``publish.dispatch`` jobs. One job is dispatched at a time."""
    store = JobStore(conn)
    stamp = _now(now)
    due = store.due(kind=PUBLISH_JOB_KIND, now=stamp, limit=max(1, min(int(limit or 20), 100)))
    results: list[dict[str, Any]] = []
    for job in due:
        results.append(
            run_dispatch_job(
                conn, job, settings=settings, adapter=adapter, actor=actor, now=stamp
            )
        )
    outcomes = Counter(str(item.get("outcome") or "") for item in results)
    return {
        "processed": len(results),
        "outcomes": dict(outcomes),
        "results": results,
        "now": stamp,
    }


# -- verification ------------------------------------------------------------


def verify_publication(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    adapter: Any = None,
    actor: str = "owner",
    now: Any = "",
) -> dict[str, Any]:
    """Ask the platform what it has for this publication. Never sends anything."""
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    if record["state"] not in ("published", "publishing", "failed"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']}; only a publication that has "
            "been sent or marked posted can be verified",
            code="invalid_state",
        )
    stamp = _now(now)
    who = _text(actor, 60) or "owner"
    platform = record["platform"]
    resolved = adapter if adapter is not None else get_adapter(platform)
    if resolved is None:
        return {
            "checked": False,
            "verified": False,
            "why": (
                f"no verified publishing adapter is available for {platform}; a manually "
                "posted record stays unverified against the platform"
            ),
            "publication": record,
        }
    if not callable(getattr(resolved, "check", None)):
        return {
            "checked": False,
            "verified": False,
            "why": "the adapter cannot look up publication status",
            "publication": record,
        }
    probe = _adapter_check(resolved, record)
    if probe.get("error"):
        why = f"platform status lookup failed: {probe['error']}"
        _update_record(
            conn,
            publication_id,
            {"verified": 0, "verify_detail": f"{why} (at {stamp})"},
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.verify_failed",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={"platform": platform, "error": str(probe["error"])},
        )
        return {
            "checked": True,
            "verified": False,
            "why": why,
            "publication": get_publication(conn, publication_id) or {},
        }
    if not probe.get("found"):
        detail = f"platform status lookup at {stamp} did not find this publication"
        _update_record(
            conn,
            publication_id,
            {"verified": 0, "verify_detail": detail},
            stamp=stamp,
        )
        audit.record(
            conn,
            "publishing.publication.verify_not_found",
            actor=who,
            entity_type="publication",
            entity_id=publication_id,
            detail={"platform": platform, "idempotency_key": record["idempotency_key"]},
        )
        return {
            "checked": True,
            "verified": False,
            "why": detail,
            "publication": get_publication(conn, publication_id) or {},
        }
    external_id = _text(probe.get("external_id"), 200) or record["external_id"]
    if not external_id:
        why = "the platform status lookup reported a record without a publication id"
        _update_record(
            conn,
            publication_id,
            {"verified": 0, "verify_detail": f"{why} (at {stamp})"},
            stamp=stamp,
        )
        return {
            "checked": True,
            "verified": False,
            "why": why,
            "publication": get_publication(conn, publication_id) or {},
        }
    detail = f"platform status lookup at {stamp} confirmed publication id {external_id} on {platform}"
    fields: dict[str, Any] = {
        "state": "published",
        "external_id": external_id,
        "url": record["url"] or _text(probe.get("url"), 500),
        "published_at": record["published_at"] or stamp,
        "verified": 1,
        "verify_detail": detail,
        "error": "",
        "recovery": "",
    }
    _update_record(conn, publication_id, fields, stamp=stamp)
    audit.record(
        conn,
        "publishing.publication.verified",
        actor=who,
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "platform": platform,
            "external_id": external_id,
            "reconciled": record["state"] in ("publishing", "failed"),
        },
    )
    if record["state"] != "published":
        _campaign_to_published(
            conn, record["campaign_id"], actor=who, publication_id=publication_id, platform=platform
        )
    return {
        "checked": True,
        "verified": True,
        "why": "",
        "detail": detail,
        "publication": get_publication(conn, publication_id) or {},
    }


# -- manual fallback ---------------------------------------------------------


def _media_entries(conn: sqlite3.Connection, record: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for ref in record["media_refs"]:
        asset_id, _raw = _ref_label(ref)
        if not asset_id:
            entries.append({"asset_id": "", "missing": True, "raw": ref})
            continue
        asset = media_library.get_asset(conn, asset_id)
        if asset is None:
            entries.append({"asset_id": asset_id, "missing": True})
            continue
        path = str(asset.get("path") or "")
        entries.append(
            {
                "asset_id": asset_id,
                "missing": False,
                "file_exists": bool(path) and Path(path).is_file(),
                "role": str(asset.get("role") or ""),
                "kind": str(asset.get("kind") or ""),
                "mime": str(asset.get("mime") or ""),
                "path": path,
                "licence": str(asset.get("licence") or ""),
                "attribution": str(asset.get("attribution") or ""),
                "rights_reviewed": bool(asset.get("rights_reviewed")),
            }
        )
    return entries


def manual_package(conn: sqlite3.Connection, publication_id: str) -> dict[str, Any]:
    """Everything the owner needs to post a publication by hand. Reads only."""
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    active = approval.active_approval(conn, record["campaign_id"])
    if active is None:
        raise PublishingError(
            "no active frozen approval exists for this campaign, so there is no approved "
            "text to package",
            code="approval_required",
        )
    frozen = active["frozen"]
    entry = _frozen_entry(frozen, record["content_item_id"]) or {}
    capability = evaluate_capability(conn, record["platform"], account_id=record["account_id"], probe=False)
    label = PLATFORM_CATALOG[record["platform"]]["label"]
    if capability["status"] == "connected":
        instruction = (
            f"{label} is connected in this build. This package is still available as the "
            "manual fallback: post it yourself, then record the post URL or id with Mark as posted."
        )
    else:
        instruction = (
            f"No verified publishing adapter can send to {label} right now "
            f"({capability['status_label']}: {'; '.join(capability['reasons'])}). "
            "Post this package on the platform yourself, then record the post URL or id "
            "with Mark as posted — the record stays unverified against the platform."
        )
    package = {
        "publication_id": record["publication_id"],
        "campaign_id": record["campaign_id"],
        "platform": record["platform"],
        "platform_label": label,
        "account_id": record["account_id"],
        "title": record["title"],
        "headline": str(entry.get("headline") or record["title"]),
        "lead": str(entry.get("lead") or ""),
        "what_happened": str(entry.get("what_happened") or ""),
        "body": str(entry.get("body") or ""),
        "why_it_matters": str(entry.get("why_it_matters") or ""),
        "key_points": list(entry.get("key_points") or []),
        "caveats": list(entry.get("caveats") or []),
        "disclosures": list(record["disclosures"]),
        "media": _media_entries(conn, record),
        "schedule_at": record["schedule_at"],
        "schedule_tz": record["schedule_tz"],
        "schedule_display": record["schedule_display"],
        "approval_id": record["approval_id"],
        "approval_hash": record["approval_hash"],
        "approval_is_active": active["approval_id"] == record["approval_id"],
        "capability": {
            "status": capability["status"],
            "label": capability["status_label"],
            "reasons": capability["reasons"],
        },
        "instructions": instruction,
    }
    package["markdown"] = render_manual_package(package)
    return package


def render_manual_package(package: dict[str, Any]) -> str:
    """Render a manual package (or a publication id's package) as plain Markdown."""
    if isinstance(package, str):
        raise PublishingError(
            "render_manual_package takes a package dict or a connection and id",
            code="invalid_request",
        )
    data = dict(package)
    lines: list[str] = [
        f"# {data.get('headline') or data.get('title') or 'Publication package'}",
        "",
        f"- platform: {data.get('platform_label') or data.get('platform')}",
        f"- publication: {data.get('publication_id')}",
        f"- approval: {data.get('approval_id')} (hash {str(data.get('approval_hash') or '')[:16]}…)",
    ]
    if data.get("schedule_at"):
        lines.append(
            f"- scheduled: {data.get('schedule_display') or data.get('schedule_at')} "
            f"({data.get('schedule_tz') or 'UTC'})"
        )
    lines += ["", "## Text", ""]
    lead = str(data.get("lead") or "").strip()
    if lead:
        lines += [lead, ""]
    for key, label in (
        ("what_happened", "What happened"),
        ("body", "Body"),
        ("why_it_matters", "Why it matters"),
    ):
        value = str(data.get(key) or "").strip()
        if value:
            lines += [f"### {label}", "", value, ""]
    key_points = [str(point) for point in (data.get("key_points") or []) if str(point).strip()]
    if key_points:
        lines += ["### Key points", ""] + [f"- {point}" for point in key_points] + [""]
    caveats = [str(item) for item in (data.get("caveats") or []) if str(item).strip()]
    if caveats:
        lines += ["### Caveats", ""] + [f"- {item}" for item in caveats] + [""]
    disclosures = [str(item) for item in (data.get("disclosures") or []) if str(item).strip()]
    if disclosures:
        lines += ["## Required disclosures", ""] + [f"- {item}" for item in disclosures] + [""]
    media = list(data.get("media") or [])
    if media:
        lines += ["## Media files", ""]
        for item in media:
            if item.get("missing"):
                lines.append(f"- missing asset: {item.get('asset_id') or item.get('raw')}")
                continue
            state = "present" if item.get("file_exists") else "MISSING ON DISK"
            lines.append(
                f"- {item.get('asset_id')} [{item.get('role')}/{item.get('kind')}] {state}: "
                f"{item.get('path')}"
            )
            if item.get("attribution"):
                lines.append(f"  attribution: {item.get('attribution')}")
            if item.get("licence"):
                lines.append(f"  licence: {item.get('licence')}")
        lines.append("")
    lines += ["## How to post this manually", "", str(data.get("instructions") or ""), ""]
    return "\n".join(lines)


def mark_posted(
    conn: sqlite3.Connection,
    publication_id: str,
    *,
    actor: str,
    external_id: str = "",
    url: str = "",
    note: str = "",
    now: Any = "",
    settings: Any = None,
) -> dict[str, Any]:
    """Record that the owner posted this package by hand. Always unverified against the platform."""
    who = _text(actor, 60)
    if not who:
        raise PublishingError(
            "marking as posted needs an actor: the record must say who made the post",
            code="missing_actor",
        )
    record = get_publication(conn, publication_id)
    if record is None:
        raise PublishingError(f"no publication {publication_id}", code="not_found")
    if record["state"] not in ("ready", "scheduled", "failed", "needs_correction"):
        raise PublishingError(
            f"publication {publication_id} is {record['state']} and cannot be marked as posted",
            code="invalid_state",
        )
    external = _text(external_id, 200)
    link = _text(url, 500)
    if not external and not link:
        raise PublishingError(
            "marking as posted needs the post URL or the platform's post id; otherwise the "
            "record has no reference to the post",
            code="validation",
        )
    if link and not (link.startswith("https://") or link.startswith("http://")):
        raise PublishingError("url must start with http:// or https://", code="validation")
    verdict = approval.verify_approval(conn, record["campaign_id"])
    if not verdict["valid"]:
        raise PublishingError(
            "approval is no longer valid: " + verdict["reason"] + ". " + RECOVERY_APPROVAL,
            code="approval_required",
        )
    stamp = _now(now)
    clean_note = _text(note, 500)
    detail = dict(record["detail"])
    detail["manual"] = {
        "actor": who,
        "at": stamp,
        "note": clean_note,
        "url": link,
        "external_id": external,
    }
    _update_record(
        conn,
        publication_id,
        {
            "state": "published",
            "external_id": external,
            "url": link,
            "published_at": stamp,
            "verified": 0,
            "verify_detail": f"marked as posted by {who} at {stamp}; not verified against the platform",
            "error": "",
            "recovery": "",
            "detail_json": _json_text(detail),
        },
        stamp=stamp,
    )
    audit.record(
        conn,
        "publishing.publication.marked_posted",
        actor=who,
        entity_type="publication",
        entity_id=publication_id,
        detail={
            "platform": record["platform"],
            "url": link,
            "external_id": external,
            "note": clean_note,
            "previous_state": record["state"],
        },
    )
    _campaign_to_published(
        conn, record["campaign_id"], actor=who, publication_id=publication_id,
        platform=record["platform"],
    )
    return get_publication(conn, publication_id) or {}
