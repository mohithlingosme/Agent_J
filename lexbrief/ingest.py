"""Source ingestion: conditional fetch, immutable raw bytes, versions and passages (R3).

Implements the acquisition half of spec §6.2 (``Fetch -> Validate -> Preserve Raw ->
Extract -> Normalise -> Segment -> Attach Metadata -> Index``) and the fetch algorithm of
spec §7.4 for one URL at a time:

* **Rights and method first.** A source whose ``rights_status`` is ``restricted`` or
  ``manual_only``, whose ``retrieval_method`` is ``manual``, or that is inactive is never
  fetched — the outcome is ``blocked`` and the fetcher is not called.
* **Conditional requests.** ``If-None-Match`` / ``If-Modified-Since`` are sent from the
  stored ``fetch_state``; HTTP 304 or an identical SHA-256 means ``unchanged`` — no new
  version, no passage extraction, and zero model calls (spec §7.4: an unchanged source
  must not trigger unnecessary LLM calls). Ingestion never calls a model at all.
* **Immutable raw bytes.** Content is stored once, content-addressed by SHA-256, with an
  exclusive create (``xb``): a second write of the same bytes is a no-op, and existing
  bytes are never rewritten (spec §6.2).
* **Versions, not edits.** Changed content becomes a new ``document_versions`` row with a
  new version number; the previous version is marked ``superseded`` and its passages stay
  readable for point-in-time retrieval. Corrections are new versions, never overwrites.
* **Bounded backoff.** Inaccessible responses increment ``consecutive_failures`` and set
  ``next_check_at`` with exponential backoff capped at seven days; success resets it.

Network is always injected: ``fetcher(url, headers) -> FetchResponse``. The default live
fetcher goes through :class:`lexbrief.scraper.http.PoliteSession`; tests pass a scripted
fake and never touch a socket.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from lexbrief import passages as passages_mod
from lexbrief.source_registry import ensure_source
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "DOCUMENT_STATUSES",
    "FetchResponse",
    "backoff_seconds",
    "conditional_headers",
    "due_entries",
    "fetch_state_for",
    "find_document_by_url",
    "get_document",
    "ingest_url",
    "list_documents",
    "list_passages",
    "list_versions",
    "live_fetcher",
    "set_document_status",
]

DOCUMENT_STATUSES = (
    "active",
    "superseded",
    "withdrawn",
    "corrected",
    "inaccessible",
    "archived",
)

MAX_BACKOFF_SECONDS = 7 * 24 * 3600

FETCHER = Callable[[str, dict[str, str]], "FetchResponse"]


@dataclass
class FetchResponse:
    """What a fetcher returns. ``status_code`` 0 with ``error`` means a transport error."""

    status_code: int = 0
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    error: str = ""


def _header(headers: dict[str, str] | None, name: str) -> str:
    wanted = name.lower()
    for key, value in (headers or {}).items():
        if str(key).lower() == wanted:
            return str(value or "")
    return ""


def conditional_headers(etag: str = "", last_modified: str = "") -> dict[str, str]:
    """The ``If-None-Match`` / ``If-Modified-Since`` headers for a stored state."""
    headers: dict[str, str] = {}
    if str(etag or "").strip():
        headers["If-None-Match"] = str(etag).strip()
    if str(last_modified or "").strip():
        headers["If-Modified-Since"] = str(last_modified).strip()
    return headers


def live_fetcher(source_id: str = "") -> FETCHER:
    """Default fetcher through the polite HTTP session; raises nothing, returns errors."""

    def fetch(url: str, headers: dict[str, str]) -> FetchResponse:
        from lexbrief.scraper.http import FetchError, PoliteSession

        user_agent = "LexBrief/0.1 (+local research agent; polite)"
        try:
            with PoliteSession(
                user_agent=user_agent, timeout=20.0, delay=0.5, retries=1
            ) as session:
                fetched = session.get(url, extra_headers=headers)
                return FetchResponse(
                    status_code=int(fetched.status_code),
                    body=bytes(fetched.content or b""),
                    headers=dict(fetched.headers or {}),
                )
        except FetchError as exc:
            return FetchResponse(
                status_code=int(exc.status or 0), error=f"FetchError: {exc}"
            )
        except Exception as exc:  # transport, policy guard, SSL...
            return FetchResponse(error=f"{type(exc).__name__}: {exc}")

    return fetch


def _parse_moment(value: str | None) -> datetime:
    if value:
        try:
            parsed = datetime.fromisoformat(str(value))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _add_seconds(stamp: str, seconds: int) -> str:
    base = _parse_moment(stamp)
    return (base + timedelta(seconds=int(seconds))).isoformat(timespec="seconds")


def backoff_seconds(polling_seconds: int, failures: int) -> int:
    """Bounded exponential backoff: poll × 2^(failures-1), at least 60 s, capped at 7 days."""
    base = max(60, int(polling_seconds or 0))
    exponent = max(0, min(int(failures) - 1, 10))
    return int(min(MAX_BACKOFF_SECONDS, base * (2**exponent)))


class _HTMLText(HTMLParser):
    _BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
        "section", "article", "blockquote", "pre", "table", "ul", "ol", "hr", "header",
        "footer", "main", "nav", "aside", "figure", "figcaption", "title",
    }
    _SKIP_TAGS = {"script", "style", "noscript", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0
        self._in_head = False

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        lower = str(tag).lower()
        if lower == "head":
            self._in_head = True
        if lower in self._SKIP_TAGS:
            self._skip += 1
        if lower in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = str(tag).lower()
        if lower == "head":
            self._in_head = False
        if lower in self._SKIP_TAGS and self._skip > 0:
            self._skip -= 1
        if lower in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip or self._in_head:
            return
        self._parts.append(str(data))

    def text(self) -> str:
        raw = "".join(self._parts)
        lines = [line.strip() for line in raw.replace("\r", "\n").split("\n")]
        out: list[str] = []
        for line in lines:
            if line:
                out.append(line)
            elif out and out[-1] != "":
                out.append("")
        return "\n".join(out).strip()


def html_to_text(body: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(str(body or ""))
        parser.close()
    except Exception:
        return str(body or "")
    return parser.text()


def _extract_text(body: bytes, content_type: str) -> tuple[str, str, float]:
    """Return ``(text, extraction_method, confidence)``; confidence 0 means unsupported."""
    mime = str(content_type or "").split(";")[0].strip().lower()
    decoded = body.decode("utf-8", errors="replace")
    lowered = decoded.lstrip()[:200].lower()
    looks_html = lowered.startswith("<!doctype html") or lowered.startswith("<html")
    if mime in ("text/html", "application/xhtml+xml") or (mime in ("", "text/plain",
                                                                  "application/octet-stream")
                                                           and looks_html):
        text = html_to_text(decoded)
        return text, "html_text", (0.75 if text.strip() else 0.0)
    if mime in ("text/plain", "") or mime.startswith("text/"):
        if mime in ("text/xml", "application/xml") or lowered.startswith("<?xml"):
            text = html_to_text(decoded)
            return text, "xml_text", (0.6 if text.strip() else 0.0)
        return decoded, "plain", (1.0 if decoded.strip() else 0.0)
    if mime in ("application/json",) or mime.endswith("+json"):
        text = decoded
        try:
            text = json.dumps(json.loads(decoded), ensure_ascii=False, indent=1)
        except ValueError:
            pass
        return text, "json_text", (0.6 if text.strip() else 0.0)
    if mime in ("application/xml", "application/xhtml+xml", "text/xml") or mime.endswith(
        "+xml"
    ):
        text = html_to_text(decoded)
        return text, "xml_text", (0.6 if text.strip() else 0.0)
    # PDF, Office documents and other binaries have no stdlib extractor: hand to manual review.
    return "", f"unsupported:{mime or 'unknown'}", 0.0


def _store_raw(raw_root: Path | None, body: bytes, sha256: str) -> str:
    """Write-once content-addressed raw store; returns the relative key (or '')."""
    if raw_root is None:
        return ""
    target = Path(raw_root) / "docs" / sha256[:2] / f"{sha256}.bin"
    if target.exists():
        return str(target.relative_to(Path(raw_root))).replace("\\", "/")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "xb") as handle:
            handle.write(body)
    except FileExistsError:
        pass
    return str(target.relative_to(Path(raw_root))).replace("\\", "/")


def _fetch_row(connection: sqlite3.Connection, source_id: str, url: str) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM fetch_state WHERE source_id = ? AND url = ?", (source_id, url)
    ).fetchone()
    return dict(row) if row is not None else {}


def fetch_state_for(connection: sqlite3.Connection, source_id: str, url: str) -> dict[str, Any] | None:
    """Return the stored fetch state (or ``None``)."""
    row = connection.execute(
        "SELECT * FROM fetch_state WHERE source_id = ? AND url = ?", (source_id, url)
    ).fetchone()
    if row is None:
        return None
    data = dict(row)
    try:
        data["detail"] = json.loads(data.pop("detail_json", "{}") or "{}")
    except ValueError:
        data["detail"] = {}
    return data


def _save_fetch_row(
    connection: sqlite3.Connection,
    *,
    source_id: str,
    url: str,
    existing: dict[str, Any],
    values: dict[str, Any],
    stamp: str,
) -> None:
    merged = {
        "etag": existing.get("etag", ""),
        "last_modified": existing.get("last_modified", ""),
        "content_sha256": existing.get("content_sha256", ""),
        "document_id": existing.get("document_id", ""),
        "last_status": existing.get("last_status", "never"),
        "last_http_status": int(existing.get("last_http_status", 0) or 0),
        "last_error": existing.get("last_error", ""),
        "last_checked_at": existing.get("last_checked_at", ""),
        "next_check_at": existing.get("next_check_at", ""),
        "consecutive_failures": int(existing.get("consecutive_failures", 0) or 0),
        "request_count": int(existing.get("request_count", 0) or 0),
        "detail_json": existing.get("detail_json", "{}") or "{}",
    }
    merged.update(values)
    connection.execute(
        """
        INSERT INTO fetch_state(
            source_id, url, etag, last_modified, content_sha256, document_id,
            last_status, last_http_status, last_error, last_checked_at, next_check_at,
            consecutive_failures, request_count, detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_id, url) DO UPDATE SET
            etag = excluded.etag,
            last_modified = excluded.last_modified,
            content_sha256 = excluded.content_sha256,
            document_id = excluded.document_id,
            last_status = excluded.last_status,
            last_http_status = excluded.last_http_status,
            last_error = excluded.last_error,
            last_checked_at = excluded.last_checked_at,
            next_check_at = excluded.next_check_at,
            consecutive_failures = excluded.consecutive_failures,
            request_count = excluded.request_count,
            detail_json = excluded.detail_json,
            updated_at = excluded.updated_at
        """,
        (
            source_id,
            url,
            merged["etag"],
            merged["last_modified"],
            merged["content_sha256"],
            merged["document_id"],
            merged["last_status"],
            merged["last_http_status"],
            merged["last_error"],
            merged["last_checked_at"],
            merged["next_check_at"],
            merged["consecutive_failures"],
            merged["request_count"],
            merged["detail_json"],
            existing.get("created_at", stamp),
            stamp,
        ),
    )


def _outcome(status: str, **extra: Any) -> dict[str, Any]:
    base = {
        "status": status,
        "source_id": "",
        "url": "",
        "document_id": "",
        "version_id": "",
        "version_number": 0,
        "passages": 0,
        "http_status": 0,
        "fetch_performed": False,
        "model_calls": 0,
        "reason": "",
        "sha256": "",
        "rights_status": "",
        "next_check_at": "",
        "consecutive_failures": 0,
        "extraction_method": "",
        "extraction_confidence": 0.0,
    }
    base.update(extra)
    return base


def ingest_url(
    connection: sqlite3.Connection,
    *,
    source_id: str,
    url: str | None = None,
    stream: str | None = None,
    fetcher: FETCHER | None = None,
    raw_root: Path | str | None = None,
    now: str | None = None,
    title: str | None = None,
    doc_type: str = "",
    issuer: str = "",
    jurisdiction: str = "",
    language: str = "",
    published_at: str = "",
    effective_from: str = "",
    effective_to: str = "",
    max_chars: int = passages_mod.DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Conditionally fetch one URL for ``source_id`` and ingest it as an immutable version."""
    stamp = now or utc_now()
    registry = ensure_source(connection, source_id, now=stamp)
    target_url = str(url or registry.get("feed_url") or registry.get("base_url") or "").strip()
    if not target_url:
        raise ValueError("url is required (and the source has no feed_url/base_url)")
    base = _outcome(
        "blocked",
        source_id=registry["source_id"],
        url=target_url,
        rights_status=registry["rights_status"],
    )

    # --- Rights and access gate: nothing is fetched unless the registry allows it. ---
    blocked_reason = ""
    if not registry["active"]:
        blocked_reason = "source is inactive"
    elif registry["rights_status"] == "restricted":
        blocked_reason = "rights_status=restricted: not permitted to fetch"
    elif registry["rights_status"] == "manual_only" or registry["retrieval_method"] == "manual":
        blocked_reason = "manual-only source: no automated fetch is permitted"
    if blocked_reason:
        existing = _fetch_row(connection, registry["source_id"], target_url)
        changed = existing.get("last_status") != "blocked"
        poll = max(60, int(registry.get("polling_seconds") or 3600))
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "last_status": "blocked",
                "last_error": blocked_reason,
                "last_checked_at": stamp,
                "next_check_at": "",
                "detail_json": json.dumps({"blocked": blocked_reason}, sort_keys=True),
            },
            stamp=stamp,
        )
        if changed:
            audit_record(
                connection,
                "ingest.blocked",
                entity_type="source",
                entity_id=registry["source_id"],
                detail={"url": target_url, "reason": blocked_reason, "polling_seconds": poll},
                source="ingest",
                created_at=stamp,
            )
        connection.commit()
        base["reason"] = blocked_reason
        return base

    existing = _fetch_row(connection, registry["source_id"], target_url)
    conditional = conditional_headers(
        existing.get("etag", ""), existing.get("last_modified", "")
    )
    poll = max(60, int(registry.get("polling_seconds") or 3600))
    request_count = int(existing.get("request_count", 0) or 0) + 1
    do_fetch = fetcher if fetcher is not None else live_fetcher(registry["source_id"])

    base["fetch_performed"] = True
    base["http_status"] = 0
    try:
        response = do_fetch(target_url, conditional)
    except Exception as exc:  # a fetcher must not be able to crash ingestion
        response = FetchResponse(error=f"{type(exc).__name__}: {exc}")

    # --- Transport failure / 5xx / 429 → inaccessible with bounded backoff. ---
    if response.error or response.status_code == 0 or response.status_code in (
        429,
        500,
        502,
        503,
        504,
    ) or response.status_code >= 500:
        failures = int(existing.get("consecutive_failures", 0) or 0) + 1
        reason = response.error or f"HTTP {response.status_code}"
        delay = backoff_seconds(poll, failures)
        next_check = _add_seconds(stamp, delay)
        prior_status = existing.get("last_status", "never")
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "last_status": "inaccessible",
                "last_http_status": int(response.status_code or 0),
                "last_error": reason[:500],
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        if prior_status != "inaccessible":
            audit_record(
                connection,
                "ingest.inaccessible",
                entity_type="source",
                entity_id=registry["source_id"],
                detail={
                    "url": target_url,
                    "http_status": int(response.status_code or 0),
                    "reason": reason[:300],
                    "backoff_seconds": delay,
                },
                source="ingest",
                created_at=stamp,
            )
        connection.commit()
        base.update(
            {
                "status": "inaccessible",
                "http_status": int(response.status_code or 0),
                "reason": reason[:500],
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    # --- 304 Not Modified → unchanged, nothing else happens. ---
    if response.status_code == 304:
        failures = 0
        next_check = _add_seconds(stamp, poll)
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "last_status": "unchanged",
                "last_http_status": 304,
                "last_error": "",
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        connection.commit()
        base.update(
            {
                "status": "unchanged",
                "http_status": 304,
                "next_check_at": next_check,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    # --- Any non-2xx (403, 404, 410, 451...) → inaccessible. ---
    if response.status_code < 200 or response.status_code >= 300:
        failures = int(existing.get("consecutive_failures", 0) or 0) + 1
        reason = f"HTTP {response.status_code}"
        delay = backoff_seconds(poll, failures)
        next_check = _add_seconds(stamp, delay)
        prior_status = existing.get("last_status", "never")
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "last_status": "inaccessible",
                "last_http_status": int(response.status_code),
                "last_error": reason,
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        if prior_status != "inaccessible":
            audit_record(
                connection,
                "ingest.inaccessible",
                entity_type="source",
                entity_id=registry["source_id"],
                detail={
                    "url": target_url,
                    "http_status": int(response.status_code),
                    "reason": reason,
                    "backoff_seconds": delay,
                },
                source="ingest",
                created_at=stamp,
            )
        connection.commit()
        base.update(
            {
                "status": "inaccessible",
                "http_status": int(response.status_code),
                "reason": reason,
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    body = bytes(response.body or b"")
    if not body:
        failures = int(existing.get("consecutive_failures", 0) or 0) + 1
        delay = backoff_seconds(poll, failures)
        next_check = _add_seconds(stamp, delay)
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "last_status": "inaccessible",
                "last_http_status": int(response.status_code),
                "last_error": "empty response body",
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        connection.commit()
        base.update(
            {
                "status": "inaccessible",
                "http_status": int(response.status_code),
                "reason": "empty response body",
                "next_check_at": next_check,
                "consecutive_failures": failures,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    sha256 = hashlib.sha256(body).hexdigest()
    content_type = _header(response.headers, "Content-Type")
    etag = _header(response.headers, "ETag")
    last_modified = _header(response.headers, "Last-Modified")
    next_check = _add_seconds(stamp, poll)

    # --- Same bytes as before (or 304-less unchanged content) → unchanged. ---
    if sha256 == existing.get("content_sha256", "") and existing.get("document_id"):
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "etag": etag or existing.get("etag", ""),
                "last_modified": last_modified or existing.get("last_modified", ""),
                "last_status": "unchanged",
                "last_http_status": int(response.status_code),
                "last_error": "",
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": 0,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        connection.commit()
        base.update(
            {
                "status": "unchanged",
                "http_status": int(response.status_code),
                "sha256": sha256,
                "next_check_at": next_check,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    # --- New or changed content: preserve raw, extract, segment, store version. ---
    raw_root_path = Path(raw_root) if raw_root is not None else None
    raw_key = _store_raw(raw_root_path, body, sha256)
    text, method, confidence = _extract_text(body, content_type)
    mime = content_type.split(";")[0].strip().lower()
    document_id = deterministic_id("doc", registry["source_id"], target_url)
    doc_row = connection.execute(
        "SELECT * FROM documents WHERE document_id = ?", (document_id,)
    ).fetchone()
    doc = dict(doc_row) if doc_row is not None else None

    if confidence <= 0 or not text.strip():
        reason = (
            f"unsupported content type {mime or 'unknown'}: manual extraction required"
            if confidence <= 0
            else "no extractable text"
        )
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "etag": etag or existing.get("etag", ""),
                "last_modified": last_modified or existing.get("last_modified", ""),
                "content_sha256": sha256,
                "document_id": document_id if doc is not None else existing.get("document_id", ""),
                "last_status": "manual_required",
                "last_http_status": int(response.status_code),
                "last_error": reason,
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": 0,
                "request_count": request_count,
                "detail_json": json.dumps(
                    {"raw_key": raw_key, "content_type": mime, "sha256": sha256},
                    sort_keys=True,
                ),
            },
            stamp=stamp,
        )
        connection.commit()
        base.update(
            {
                "status": "manual_required",
                "http_status": int(response.status_code),
                "reason": reason,
                "sha256": sha256,
                "next_check_at": next_check,
                "extraction_method": method,
                "extraction_confidence": confidence,
                "document_id": existing.get("document_id", ""),
            }
        )
        return base

    # A document whose exact bytes were already stored (e.g. content changed back) is unchanged.
    known_version = connection.execute(
        "SELECT version_id, version_number FROM document_versions"
        " WHERE document_id = ? AND sha256 = ?",
        (document_id, sha256),
    ).fetchone()
    if known_version is not None:
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "etag": etag or existing.get("etag", ""),
                "last_modified": last_modified or existing.get("last_modified", ""),
                "content_sha256": sha256,
                "document_id": document_id,
                "last_status": "unchanged",
                "last_http_status": int(response.status_code),
                "last_error": "",
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": 0,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        connection.commit()
        base.update(
            {
                "status": "unchanged",
                "http_status": int(response.status_code),
                "sha256": sha256,
                "next_check_at": next_check,
                "document_id": document_id,
                "version_id": known_version[0],
                "version_number": int(known_version[1]),
            }
        )
        return base

    extracted = passages_mod.extract_passages(text, max_chars=max_chars)
    stream_value = (stream or str(registry.get("streams") or "T")[0] or "T").upper()[:1]
    if stream_value not in ("T", "C", "L", "W"):
        stream_value = "T"
    doc_title = title if title is not None else (doc["title"] if doc else "")
    doc_jurisdiction = jurisdiction or (doc["jurisdiction"] if doc else "")
    doc_issuer = issuer or (doc["issuer"] if doc else "")
    doc_type_value = doc_type or (doc["doc_type"] if doc else "")
    doc_language = language or (doc["language"] if doc else "")
    doc_mime = mime or (doc["mime_type"] if doc else "")

    try:
        if doc is None:
            connection.execute(
                """
                INSERT INTO documents(
                    document_id, source_id, stream, canonical_url, title, doc_type,
                    issuer, jurisdiction, language, mime_type, status,
                    current_version_id, version_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '', 0, ?, ?)
                """,
                (
                    document_id,
                    registry["source_id"],
                    stream_value,
                    target_url,
                    doc_title,
                    doc_type_value,
                    doc_issuer,
                    doc_jurisdiction,
                    doc_language,
                    doc_mime,
                    stamp,
                    stamp,
                ),
            )
            version_number = 1
            change_reason = "new"
        else:
            version_number = (
                int(
                    connection.execute(
                        "SELECT COALESCE(MAX(version_number), 0) FROM document_versions"
                        " WHERE document_id = ?",
                        (document_id,),
                    ).fetchone()[0]
                )
                + 1
            )
            change_reason = "changed"
            connection.execute(
                """
                UPDATE documents SET
                    stream = ?, title = ?, doc_type = ?, issuer = ?, jurisdiction = ?,
                    language = ?, mime_type = ?, status = 'active', version_count = ?,
                    updated_at = ?
                WHERE document_id = ?
                """,
                (
                    stream_value,
                    doc_title,
                    doc_type_value,
                    doc_issuer,
                    doc_jurisdiction,
                    doc_language,
                    doc_mime,
                    version_number,
                    stamp,
                    document_id,
                ),
            )
            connection.execute(
                "UPDATE document_versions SET status = 'superseded'"
                " WHERE document_id = ? AND status = 'active'",
                (document_id,),
            )

        version_id = deterministic_id("ver", document_id, sha256)
        connection.execute(
            """
            INSERT INTO document_versions(
                version_id, document_id, version_number, canonical_url, retrieval_url,
                sha256, raw_key, byte_size, mime_type, title, published_at,
                effective_from, effective_to, retrieved_at, extraction_method,
                extraction_confidence, char_count, passage_count, etag, last_modified,
                change_reason, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                version_id,
                document_id,
                version_number,
                target_url,
                target_url,
                sha256,
                raw_key,
                len(body),
                doc_mime,
                doc_title,
                str(published_at or ""),
                str(effective_from or ""),
                str(effective_to or ""),
                stamp,
                method,
                float(confidence),
                len(text),
                len(extracted),
                etag,
                last_modified,
                change_reason,
                stamp,
            ),
        )
        for passage in extracted:
            passage_id = deterministic_id("psg", version_id, str(passage["ordinal"]))
            connection.execute(
                """
                INSERT INTO passages(
                    passage_id, document_id, version_id, ordinal, kind, section_ref,
                    page_no, paragraph_no, char_start, char_end, char_count, text,
                    text_sha256, token_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    passage_id,
                    document_id,
                    version_id,
                    passage["ordinal"],
                    passage["kind"],
                    passage["section_ref"],
                    passage["page_no"],
                    passage["paragraph_no"],
                    passage["char_start"],
                    passage["char_end"],
                    passage["char_count"],
                    passage["text"],
                    passage["text_sha256"],
                    passage["token_count"],
                    stamp,
                ),
            )
        connection.execute(
            """
            UPDATE documents SET current_version_id = ?, version_count = ?, updated_at = ?
             WHERE document_id = ?
            """,
            (version_id, version_number, stamp, document_id),
        )
        _save_fetch_row(
            connection,
            source_id=registry["source_id"],
            url=target_url,
            existing=existing,
            values={
                "etag": etag or "",
                "last_modified": last_modified or "",
                "content_sha256": sha256,
                "document_id": document_id,
                "last_status": change_reason,
                "last_http_status": int(response.status_code),
                "last_error": "",
                "last_checked_at": stamp,
                "next_check_at": next_check,
                "consecutive_failures": 0,
                "request_count": request_count,
            },
            stamp=stamp,
        )
        audit_record(
            connection,
            f"document.{change_reason}",
            entity_type="document",
            entity_id=document_id,
            detail={
                "version_id": version_id,
                "version_number": version_number,
                "sha256": sha256,
                "source_id": registry["source_id"],
                "passages": len(extracted),
                "stream": stream_value,
            },
            source="ingest",
            created_at=stamp,
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    base.update(
        {
            "status": change_reason,
            "http_status": int(response.status_code),
            "document_id": document_id,
            "version_id": version_id,
            "version_number": version_number,
            "passages": len(extracted),
            "sha256": sha256,
            "next_check_at": next_check,
            "extraction_method": method,
            "extraction_confidence": confidence,
        }
    )
    return base


def due_entries(
    connection: sqlite3.Connection, *, now: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    """Fetch-state rows whose ``next_check_at`` has arrived (bounded by ``limit``)."""
    stamp = now or utc_now()
    rows = connection.execute(
        """
        SELECT * FROM fetch_state
         WHERE next_check_at <> '' AND next_check_at <= ?
         ORDER BY next_check_at ASC, source_id ASC, url ASC
         LIMIT ?
        """,
        (stamp, int(limit)),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        data = dict(row)
        try:
            data["detail"] = json.loads(data.pop("detail_json", "{}") or "{}")
        except ValueError:
            data["detail"] = {}
        out.append(data)
    return out


def _doc_view(connection: sqlite3.Connection, row: Any) -> dict[str, Any]:
    data = dict(row)
    current = connection.execute(
        "SELECT * FROM document_versions WHERE version_id = ?",
        (data.get("current_version_id", ""),),
    ).fetchone()
    data["current_version"] = dict(current) if current is not None else None
    return data


def get_document(connection: sqlite3.Connection, document_id: str) -> dict[str, Any] | None:
    """Return a document with its current version, or ``None``."""
    row = connection.execute(
        "SELECT * FROM documents WHERE document_id = ?", (str(document_id or ""),)
    ).fetchone()
    return _doc_view(connection, row) if row is not None else None


def find_document_by_url(
    connection: sqlite3.Connection, source_id: str, url: str
) -> dict[str, Any] | None:
    """Return the document for ``(source_id, canonical url)`` or ``None``."""
    row = connection.execute(
        "SELECT * FROM documents WHERE source_id = ? AND canonical_url = ?",
        (str(source_id or ""), str(url or "")),
    ).fetchone()
    return _doc_view(connection, row) if row is not None else None


def list_documents(
    connection: sqlite3.Connection,
    *,
    source_id: str | None = None,
    stream: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """List documents, newest first, optionally filtered."""
    clauses: list[str] = []
    params: list[Any] = []
    if source_id:
        clauses.append("source_id = ?")
        params.append(str(source_id))
    if stream:
        clauses.append("stream = ?")
        params.append(str(stream).upper())
    if status:
        clauses.append("status = ?")
        params.append(str(status))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = connection.execute(
        f"SELECT * FROM documents{where} ORDER BY updated_at DESC, document_id ASC",
        params,
    ).fetchall()
    return [_doc_view(connection, row) for row in rows]


def list_versions(connection: sqlite3.Connection, document_id: str) -> list[dict[str, Any]]:
    """All versions of a document in version-number order."""
    rows = connection.execute(
        "SELECT * FROM document_versions WHERE document_id = ? ORDER BY version_number ASC",
        (str(document_id or ""),),
    ).fetchall()
    return [dict(row) for row in rows]


def list_passages(connection: sqlite3.Connection, version_id: str) -> list[dict[str, Any]]:
    """All passages of a version in ordinal order."""
    rows = connection.execute(
        "SELECT * FROM passages WHERE version_id = ? ORDER BY ordinal ASC",
        (str(version_id or ""),),
    ).fetchall()
    return [dict(row) for row in rows]


def set_document_status(
    connection: sqlite3.Connection,
    document_id: str,
    status: str,
    *,
    reason: str = "",
    actor: str = "owner",
    now: str | None = None,
) -> dict[str, Any]:
    """Change a document's lifecycle status (spec §6.3) and append an audit row."""
    wanted = str(status or "").strip().lower()
    if wanted not in DOCUMENT_STATUSES:
        raise ValueError(f"status must be one of {DOCUMENT_STATUSES}")
    row = connection.execute(
        "SELECT * FROM documents WHERE document_id = ?", (str(document_id or ""),)
    ).fetchone()
    if row is None:
        raise LookupError(f"unknown document: {document_id}")
    before = str(row["status"])
    stamp = now or utc_now()
    connection.execute(
        "UPDATE documents SET status = ?, updated_at = ? WHERE document_id = ?",
        (wanted, stamp, document_id),
    )
    audit_record(
        connection,
        "document.status",
        actor=actor,
        entity_type="document",
        entity_id=str(document_id),
        detail={"before": before, "after": wanted, "reason": str(reason or "")},
        source="ingest",
        created_at=stamp,
    )
    connection.commit()
    return get_document(connection, document_id) or {}
