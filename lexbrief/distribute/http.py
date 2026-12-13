"""The one way a distribution adapter reaches the internet.

Nothing in :mod:`lexbrief.distribute` opens a socket on its own. Every request goes through
:class:`Transport` here, because four separate rules all have to hold at the same moment and
duplicating them in five adapters is how one of them gets forgotten:

* :func:`lexbrief.policy.guard` runs **before** the socket opens and again on every redirect, so
  a platform that answers with a ``Location:`` pointing at a metered host is refused rather than
  followed. The budget is zero and an open connection to a paid endpoint is already a violation.
* Every attempt lands in ``provider_calls`` with ``cost_inr = 0`` — including the refused and the
  failed ones. A ledger that only records successes is marketing, not a record.
* A credential never leaves this module's local variables. It is placed in one request header, it
  is not written to a row, a log, a report or a returned structure, and :func:`redact` is what
  keeps a platform's own error text from pasting a token into the audit trail.
* A non-2xx answer is a :class:`Response`, not an exception. ``403 insufficient permissions`` and
  ``cannot reach the host at all`` are different facts and an adapter has to be able to tell them
  apart; urllib raises on both, so the distinction is made here and handed back whole.

Transport failure, refusal and rejection all return; only a bug raises.
"""

from __future__ import annotations

import json
import mimetypes
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief import policy
from lexbrief.providers.catalogue import NOT_EXPOSED
from lexbrief.providers.registry import (
    CallOutcome,
    ProviderRegistry,
    spec_for,
)

#: How many redirects one request may follow before this gives up. The platforms in use answer in
#: one hop at most; a longer chain is a misconfiguration or a trap, and following it silently is
#: not something a publishing tool should do.
MAX_REDIRECTS = 5

DEFAULT_TIMEOUT_SECONDS = 30.0

#: Header names whose whole value is dropped, to the end of the line, when a platform pastes a
#: request header into its own error message. Over-redacting a sentence is recoverable; a leaked
#: token in an audit file is not.
SECRET_HEADERS = (
    "authorization",
    "cookie",
    "proxy-authorization",
    "x-api-key",
    "x-auth-token",
    "x-cf-api-token",
)

_SECRET_QUERY = ("access_token", "token", "sig", "signature", "api_key", "key", "client_secret")

#: ``name=value`` pairs that are credentials wherever they turn up — a query string, a JSON body,
#: or a platform echoing back the URL it failed to fetch. One token each, so a message that keeps
#: going after the value still says what happened.
_SECRET_PAIR = re.compile(
    r"(?i)\b(access_token|refresh_token|client_secret|id_token|api_key|apikey|token|signature"
    r"|password|secret)\b(\"?\s*[=:]\s*\"?)([^\s,;\"'}&]+)"
)

#: A vendor CLI's own flag form, which is how a deploy command carries a secret when an owner writes
#: one: ``wrangler pages deploy --api-key=…``. Deployment commands are recorded on the ledger row, so
#: the value has to go before the string is stored. The leading ``--`` is what makes this safe to
#: apply broadly: ordinary prose about a "key" or a "token" is left as it is, and only a flag whose
#: own name says it holds a credential is cut.
_SECRET_FLAG = re.compile(
    r"(?i)(--[\w-]*(?:key|token|secret|password|credential|auth)[\w-]*\s*[=:]\s*)([^\s;]+)"
)

_STATUS_FROM_ERROR = {
    429: "rate_limited",
    503: "unavailable",
}


class TransportError(RuntimeError):
    """The request could not be made at all: DNS, TLS, a timeout, or a policy refusal."""


@dataclass
class Response:
    """What came back, and the honest record of the attempt.

    ``detail`` is what gets stored: the platform's own message when it sent one, the refusal
    reason when policy stopped the call, or the exception name when the network did. It is
    always redacted before it is set.
    """

    status: int = 0
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    url: str = ""
    seconds: float = 0.0
    error: str = ""
    detail: str = ""
    attempts: int = 0
    guarded: bool = True

    @property
    def ok(self) -> bool:
        return 200 <= int(self.status or 0) < 300 and not self.error

    def text(self, *, limit: int = 4000) -> str:
        return self.body.decode("utf-8", "replace")[:limit]

    def json(self) -> Any:
        """Parsed body, or ``None`` when the platform did not answer in JSON."""
        try:
            return json.loads(self.body.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            return None

    def header(self, name: str) -> str:
        for key, value in self.headers.items():
            if str(key).lower() == str(name).lower():
                return str(value)
        return ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": int(self.status or 0),
            "ok": self.ok,
            "url": redact_url(self.url),
            "seconds": round(float(self.seconds), 3),
            "bytes": len(self.body or b""),
            "error": self.error[:400],
            "detail": self.detail[:800],
            "attempts": int(self.attempts),
            "guarded": self.guarded,
        }


def mask_literals(text: str, secrets: Sequence[str]) -> str:
    """Replace every known credential *value* with a marker, longest first.

    :func:`redact` works on shapes — ``token=abc`` and ``Authorization: abc`` — and that is enough
    for a well-formed message. It is not enough for the common real one: a CLI that writes
    ``ERROR: token cft_9931zz rejected`` has printed a live credential in a sentence with no
    pattern in it. Only a value-aware pass can catch that, and only the caller knows the values, so
    the caller hands them in. :func:`lexbrief.distribute.credentials.secret_values` is the one place
    that list is built; this module deliberately does not import it, so the transport keeps no
    knowledge of where credentials live and stays usable with none.
    """
    out = str(text or "")
    for secret in sorted({str(s) for s in secrets if len(str(s or "")) >= 4}, key=len, reverse=True):
        out = out.replace(secret, "<redacted>")
    return out


def redact(value: object, *, secrets: Sequence[str] = ()) -> str:
    """Strip anything credential-shaped from text a platform or a vendor CLI produced.

    Four passes, in this order because the most certain one should get first refusal. A literal from
    ``secrets`` is a known credential, so it goes first (:func:`mask_literals`). Then
    :data:`_SECRET_PAIR` replaces one token's worth of a ``name=value`` credential and leaves the
    sentence around it readable, :data:`_SECRET_FLAG` does the same for a CLI flag
    (``--api-key=…``) on a command line, and last the coarse header pass drops whatever follows a
    pasted header to the end of its line, since a header value may contain a space.
    """
    text = mask_literals(str(value if value is not None else ""), secrets)
    text = _SECRET_PAIR.sub(lambda match: f"{match.group(1)}{match.group(2)}<redacted>", text)
    text = _SECRET_FLAG.sub(lambda match: f"{match.group(1)}<redacted>", text)
    for name in SECRET_HEADERS:
        text = _scrub(text, name)
    return text


def redact_url(url: object) -> str:
    """A URL with any query credential replaced, safe to store and print."""
    text = str(url or "")
    if "?" not in text:
        return text
    base, _, query = text.partition("?")
    kept: list[str] = []
    for pair in query.split("&"):
        name, sep, value = pair.partition("=")
        if sep and any(marker in name.lower() for marker in _SECRET_QUERY):
            kept.append(f"{name}=<redacted>")
        else:
            kept.append(pair)
    return f"{base}?{'&'.join(kept)}" if kept else base


def _scrub(text: str, name: str) -> str:
    """Replace one header's value with a marker, keeping the header name visible.

    Only the value is dropped. ``Authorization: <redacted>`` still tells an owner which control
    was in the request, which is what a report needs; the token itself is not report material.
    """
    lowered = text.lower()
    needle = name.lower()
    index = lowered.find(needle)
    if index < 0:
        return text
    head = text[: index + len(name)]
    tail = text[index + len(name):]
    # A header is ``Name: value``; a query pair is ``name=value``. Take whichever separator comes
    # first and drop everything after it up to the end of that line, which is where a header value
    # ends anyway. The separator itself is kept: dropping the colon would turn "Authorization:"
    # into "Authorization", which no longer reads like the control it names.
    candidates = [tail.find(marker) for marker in (":", "=") if marker in tail]
    if not candidates:
        return f"{head}: <redacted>"
    split = min(candidates)
    line_end = tail.find("\n", split)
    value_end = len(tail) if line_end < 0 else line_end
    separator = tail[split]
    spacing = ": " if separator == ":" else "="
    return f"{head}{spacing}<redacted>{tail[value_end:]}"


def content_type_for(name: str) -> str:
    """The MIME type a platform needs for a file, from its extension alone.

    Accepts a bare suffix or a whole filename, because the one caller that matters
    (:func:`multipart_body`) has a filename in hand. A short table is tried first — some platforms
    want a particular spelling, and ``mimetypes`` answers ``.js`` with ``text/javascript`` — then the
    standard library's own map, which knows the video containers this project's renders can produce.
    A name with no usable extension still answers ``application/octet-stream`` rather than guessing: a
    platform that is told the wrong MIME type rejects the upload, and the rejection is a harder thing
    to diagnose than an honest "unknown".
    """
    text = str(name or "").strip().lower()
    extension = text if text.startswith(".") else Path(text).suffix
    value = {
        ".html": "text/html",
        ".css": "text/css",
        ".js": "application/javascript",
        ".json": "application/json",
        ".xml": "application/xml",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".ico": "image/x-icon",
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
        ".mpg": "video/mpeg",
        ".mpeg": "video/mpeg",
        ".srt": "application/x-subrip",
        ".vtt": "text/vtt",
        ".pdf": "application/pdf",
    }.get(extension)
    if value:
        return value
    # The table above exists because a few types have a spelling a particular platform wants, not
    # because the standard library does not know extensions. For everything else it does: a .webm or
    # .mkv recording is a video, and reporting it as an unknown file would make the YouTube channel
    # refuse a file the platform accepts. An extension nobody has heard of still answers
    # ``application/octet-stream``, which is the honest "unknown" the docstring promises.
    guessed = mimetypes.guess_type(f"file{extension}" if extension else str(name or ""))[0]
    return guessed or "application/octet-stream"


def multipart_body(
    fields: Mapping[str, object], files: tuple[tuple[str, bytes, str], ...] = ()
) -> tuple[bytes, str]:
    """Build a ``multipart/form-data`` payload by hand.

    The platforms this build talks to want it in different shapes — Cloudflare wants a ``value``
    part plus a ``metadata`` JSON part per file — and the standard library has no encoder. Doing
    it here means one place gets the boundary and the CRLF handling right, and a test can read the
    exact bytes that would go out without a network.

    Each entry in ``files`` is ``(name, content, filename)``; the caller's content type is applied
    from :func:`content_type_for` on the filename's extension.
    """
    import secrets

    boundary = f"lexbrief-{secrets.token_hex(12)}"
    out = bytearray()
    for name, value in fields.items():
        out += f"--{boundary}\r\n".encode("utf-8")
        out += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        out += str(value if value is not None else "").encode("utf-8")
        out += b"\r\n"
    for name, content, filename in files:
        out += f"--{boundary}\r\n".encode("utf-8")
        out += (
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type_for(filename)}\r\n\r\n"
        ).encode("utf-8")
        out += bytes(content or b"")
        out += b"\r\n"
    out += f"--{boundary}--\r\n".encode("utf-8")
    return bytes(out), f"multipart/form-data; boundary={boundary}"


class Transport:
    """Guarded, recorded HTTP for the publish and analytics capabilities.

    ``conn`` is optional on purpose: an adapter can be used with no database to build and inspect
    a request, and the ledger only appears when there is somewhere to write it. ``opener`` is the
    seam a test injects in place of the real socket — it takes ``(url, method, body, headers,
    timeout)`` and returns ``(status, headers, body_bytes)``, after policy has already been applied.

    ``secrets`` is the caller's list of credential *values* — built by
    :func:`lexbrief.distribute.credentials.secret_values`, which is the only thing that knows where
    they live. They are held on the instance, never sent anywhere, and every string this transport
    produces has them removed.
    """

    def __init__(
        self,
        *,
        provider_id: str,
        capability: str = "publish",
        conn: Any = None,
        item_id: str = "",
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        opener: Callable[..., tuple[int, Mapping[str, str], bytes]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        secrets: Sequence[str] = (),
    ) -> None:
        self.provider_id = str(provider_id or "")
        self.secrets = tuple(str(s) for s in secrets if str(s or ""))
        try:
            self.spec = spec_for(self.provider_id)
        except LookupError as exc:
            raise TransportError(str(exc)) from None
        if capability != self.spec.capability:
            # A "publish" adapter borrowing the analytics allow-list would be the exact hole the
            # capability split exists to close, so the declared capability wins.
            raise TransportError(
                f"{self.provider_id} is declared for capability "
                f"'{self.spec.capability}', not '{capability}'"
            )
        self.capability = capability
        self.conn = conn
        self.item_id = str(item_id or "")
        self.timeout = float(timeout)
        self._opener = opener or _urlopen
        self._clock = clock
        self.attempts = 0
        self.calls: list[dict[str, Any]] = []

    # -- sending -------------------------------------------------------------

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        content_type: str = "",
    ) -> Response:
        """One guarded request, following redirects by hand so every hop is checked."""
        verb = str(method or "GET").upper()
        payload = b"" if body is None else bytes(body)
        sent_headers = dict(headers or {})
        if content_type:
            sent_headers.setdefault("Content-Type", content_type)
        started = self._clock()
        current = str(url)
        hops = 0
        while True:
            try:
                policy.guard(
                    current,
                    capability=self.capability,
                    provider=self.provider_id,
                    method=verb,
                )
            except policy.PolicyViolation as exc:
                self._record("refused", started, detail=str(exc), url=current)
                return Response(
                    status=0,
                    url=current,
                    seconds=round(self._clock() - started, 3),
                    error="policy_refused",
                    detail=str(exc),
                    attempts=self.attempts,
                    guarded=False,
                )
            try:
                self.attempts += 1
                status, response_headers, response_body = self._opener(
                    current, verb, payload, sent_headers, self.timeout
                )
            except Exception as exc:  # a dead host is an outcome, not a crash
                self._record("error", started, detail=f"{type(exc).__name__}: {exc}", url=current)
                return Response(
                    status=0,
                    url=current,
                    seconds=round(self._clock() - started, 3),
                    error=type(exc).__name__,
                    detail=redact(str(exc), secrets=self.secrets),
                    attempts=self.attempts,
                )
            location = ""
            for key, value in dict(response_headers or {}).items():
                if str(key).lower() == "location":
                    location = str(value)
                    break
            if status in (301, 302, 303, 307, 308) and location and hops < MAX_REDIRECTS:
                hops += 1
                current = urllib.request.urljoin(current, location)
                if status == 303:
                    verb, payload, sent_headers = "GET", b"", dict(sent_headers)
                    sent_headers.pop("Content-Type", None)
                continue
            break

        response = Response(
            status=int(status or 0),
            body=bytes(response_body or b""),
            headers={str(k): str(v) for k, v in dict(response_headers or {}).items()},
            url=current,
            seconds=round(self._clock() - started, 3),
            attempts=self.attempts,
        )
        if response.ok:
            # A successful answer is the *usual* place a provider states its remaining allowance —
            # ``X-YouTube-Quota-Remaining: 9900`` comes with a 200, not with an error. Recording it only
            # on failures would leave the provider row saying "not exposed by provider" for a platform
            # that says it on every call, which is the opposite of the rule this whole package exists to
            # keep: a displayed number came from the provider.
            self._record(
                "ok",
                started,
                detail=_first_line(response, self.secrets),
                url=current,
                quota_reported=_quota_reported(response),
            )
            return response
        if not self.spec.manual_only:
            # Quota headers are the one place a provider states its own allowance, and §7's rule is
            # that a displayed number came from the provider. Record them when they are there.
            quota = _quota_reported(response)
            status_name = _STATUS_FROM_ERROR.get(response.status, "error")
            self._record(
                status_name,
                started,
                detail=_error_detail(response, self.secrets),
                url=current,
                quota_reported=quota,
            )
        else:
            self._record(
                "refused",
                started,
                detail=_error_detail(response, self.secrets),
                url=current,
            )
        response.error = f"http_{response.status}"
        response.detail = _error_detail(response, self.secrets)
        return response

    def json(
        self,
        method: str,
        url: str,
        *,
        payload: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return self.request(
            method, url, body=body, headers=headers, content_type="application/json"
        )

    # -- the ledger ----------------------------------------------------------

    def _record(
        self,
        status: str,
        started: float,
        *,
        detail: str,
        url: str,
        quota_reported: str = NOT_EXPOSED,
    ) -> None:
        entry = {
            "status": status,
            "detail": redact(detail, secrets=self.secrets)[:800],
            "url": redact_url(url),
            "seconds": round(self._clock() - started, 3),
        }
        self.calls.append(entry)
        if self.conn is None:
            return
        ProviderRegistry(self.conn).record_call(
            CallOutcome(
                provider_id=self.provider_id,
                status=status,
                seconds=entry["seconds"],
                detail=f"{entry['url']}: {entry['detail']}"[:800],
                item_id=self.item_id,
                capability=self.capability,
                quota_reported=quota_reported,
                cost_inr=0.0,
            )
        )

    def ledger(self) -> list[dict[str, Any]]:
        """This instance's own record, for a report that does not want to read the table."""
        return list(self.calls)

    def summary(self) -> dict[str, Any]:
        """Counts an owner can act on: how many tries, how many of each kind, to which hosts."""
        by_status: dict[str, int] = {}
        for entry in self.calls:
            by_status[str(entry["status"])] = by_status.get(str(entry["status"]), 0) + 1
        return {
            "provider_id": self.provider_id,
            "capability": self.capability,
            "requests": len(self.calls),
            "by_status": by_status,
            "seconds": round(sum(float(e["seconds"]) for e in self.calls), 3),
            "cost_inr": 0.0,
            "hosts": sorted({_host_of(str(e["url"])) for e in self.calls}),
        }


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(str(url or "")).hostname or "").lower()


def _urlopen(
    url: str, method: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, dict[str, str], bytes]:
    """The real socket. Kept this small so :class:`Transport` is testable without one."""
    request = urllib.request.Request(  # noqa: S310 - the URL was policy-guarded by the caller
        url,
        data=body or None,
        method=method,
        headers=dict(headers or {}),
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return (
                int(response.status or 200),
                {str(k): str(v) for k, v in dict(response.headers).items()},
                bytes(response.read()),
            )
    except urllib.error.HTTPError as exc:
        payload = b""
        try:
            payload = bytes(exc.read())
        except Exception:  # noqa: BLE001 - a body that will not read is still a status
            payload = b""
        return (
            int(exc.code or 0),
            {str(k): str(v) for k, v in dict(exc.headers or {}).items()},
            payload,
        )


def _first_line(response: Response, secrets: Sequence[str] = ()) -> str:
    body = response.json()
    if isinstance(body, dict):
        result = body.get("result")
        if isinstance(result, dict) and result:
            return "accepted"
        if body.get("success") is True:
            return "accepted"
    return redact(f"{response.status} {len(response.body)} bytes", secrets=secrets)


def _error_detail(response: Response, secrets: Sequence[str] = ()) -> str:
    """The platform's own words, which is the only honest reason to show to an owner."""
    body = response.json()
    if isinstance(body, dict):
        for key in ("errors", "error"):
            value = body.get(key)
            message = _message_from(value, secrets)
            if message:
                return message
        message = _message_from(body, secrets)
        if message:
            return message
    text = " ".join(redact(response.text(), secrets=secrets).split())
    return text[:400] or f"HTTP {response.status} with no message"


def _message_from(value: Any, secrets: Sequence[str] = ()) -> str:
    if isinstance(value, str) and value.strip():
        return redact(value.strip(), secrets=secrets)[:400]
    if isinstance(value, list):
        parts = [_message_from(item, secrets) for item in value]
        return "; ".join(part for part in parts if part)[:400]
    if isinstance(value, dict):
        for key in ("message", "reason", "detail"):
            found = value.get(key)
            if isinstance(found, str) and found.strip():
                code = value.get("code") or value.get("error_code") or value.get("reason") or ""
                prefix = f"{code}: " if code else ""
                return redact(f"{prefix}{found.strip()}", secrets=secrets)[:400]
        parts = [_message_from(item, secrets) for item in value.values()]
        return "; ".join(part for part in parts if part)[:400]
    return ""


def _quota_reported(response: Response) -> str:
    """A quota the provider stated in a header, or ``not exposed by provider``.

    Three spellings are matched because the platforms this build talks to each named theirs
    differently before anyone agreed: Google sends ``X-YouTube-Quota-Remaining``, Cloudflare
    ``CF-RateLimit-*``, and Meta's Graph API ``X-App-Usage`` / ``X-Page-Usage`` holding a JSON
    percentage. All three are the provider's own measurement of what it allowed, which is the only
    kind of number §7 permits on screen.
    """
    found: list[str] = []
    for name, value in response.headers.items():
        lowered = str(name).lower()
        if "ratelimit" in lowered or "quota" in lowered or "usage" in lowered or lowered == "retry-after":
            found.append(f"{name}: {str(value)[:80]}")
    return "; ".join(sorted(found))[:400] or NOT_EXPOSED


def bearer(token: object) -> dict[str, str]:
    """The one helper that builds an ``Authorization`` header, so the format lives in one place."""
    value = str(token or "").strip()
    if not value:
        raise TransportError("no access token: refusing to send an unauthenticated request")
    return {"Authorization": f"Bearer {value}"}
