"""The YouTube channel: an owner-authorised upload of a file that is really on this disk.

Two things make this adapter different from the website one, and both are load-bearing:

* **The credentials are the owner's, and one of the steps cannot be automated.** Google requires the
  account holder to approve the upload scope in a browser. :func:`authorize` builds that URL from the
  owner's own registered *Desktop app* client, serves the loopback redirect this program is told to
  use, and exchanges the code at the endpoint the client file declares. Nothing here registers an
  app, invents a client id, or drives someone else's browser. Until that one step has happened the
  channel reports ``deferred`` with the command to run — it does not pretend to be configured.
* **The upload costs quota, and quota is the owner's to see.** An upload is roughly 100 units of a
  free 10,000-unit daily allowance. This module never prints a number it has not been given: the
  provider's own ``X-YouTube-Quota-*`` response headers are what land in ``providers.quota_reported``
  (see :func:`lexbrief.distribute.http._quota_reported`), and the documented estimate is quoted once,
  in the catalogue, with its source.

The bytes go up as a resumable upload in chunks, read a chunk at a time. A 300 MB recording must not
be loaded into memory on an 8 GB machine that is also running a local model, so the file is streamed
and each chunk carries a ``Content-Range``. Chunk URLs come from Google's own ``Location`` header and
still pass through :func:`lexbrief.policy.guard` like every other request. Between chunks Google answers
``308 Resume Incomplete``, which is neither a success to report nor a failure to stop on; the loop reads
it as "keep going", and the whole byte phase leaves the ledger as one row rather than seventy-five.

The video's privacy is ``private`` unless the owner sets ``LEXBRIEF_YT_PRIVACY``. A publish that the
platform accepted and that nobody outside the account can see is exactly what "nothing goes out until
I say so" means, and the row says which of the two it is.
"""

from __future__ import annotations

import copy
import secrets as _secrets
import sqlite3
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping

from lexbrief.config import Settings
from lexbrief.distribute import controls, credentials, http, pieces, store
from lexbrief.providers.catalogue import NOT_EXPOSED, spec_for
from lexbrief.providers.registry import CallOutcome, ProviderRegistry
from lexbrief.storage.repo import utc_now

PLATFORM = "youtube"

#: The declared route. Everything this module sends goes through a transport built with it, so the
#: allow-list, the ledger and the cost rule are the shared ones rather than a second copy.
PROVIDER_ID = "youtube-upload"

#: Upload scope only. It is the narrowest thing that can publish a video, and asking for more would
#: be a broader grant than this channel needs.
SCOPES = ("https://www.googleapis.com/auth/youtube.upload",)

#: Google's documented endpoints for a Data API v3 upload and for reading a video back.
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"

#: The consent page. Never fetched by this program — a machine cannot approve anything — it is printed
#: for the owner's browser, which is the documented flow for an installed application.
CONSENT_URL = "https://accounts.google.com/o/oauth2/v2/auth"

#: Resumable chunks must be a multiple of 256 KiB. 4 MiB is the balance between a home connection's
#: round trips and the number of ledger-free sends one upload makes.
CHUNK_BYTES = 4 * 1024 * 1024

#: The environment overrides an owner can point the channel at.
VIDEO_ENV = "LEXBRIEF_YT_VIDEO"
PACK_ENV = "LEXBRIEF_YT_PACK"
PRIVACY_ENV = "LEXBRIEF_YT_PRIVACY"
TITLE_ENV = "LEXBRIEF_YT_TITLE"

#: ``private`` is the only default. Anything wider has to be a setting the owner wrote.
PRIVACIES = ("private", "unlisted", "public")

#: YouTube's own field limits. Truncation is reported rather than done quietly, and an over-long
#: title is a rejected upload rather than a shorter truth.
TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5000
TAGS_LIMIT = 500

#: Google's id for the "News & Politics" category. The list is served by the API itself —
#: ``GET /youtube/v3/videoCategories?part=snippet&regionCode=IN`` — and 25 is its published value for
#: this category. It is a named constant with an override rather than a string buried in a body,
#: because a wrong id is a rejected upload and an owner should be able to change it without a code edit.
NEWS_CATEGORY_ID = "25"
CATEGORY_ENV = "LEXBRIEF_YT_CATEGORY"

#: A resumable upload answers this while it still wants more bytes. It is not success and not failure,
#: and treating it as either would break every upload longer than one chunk: as a failure the row says
#: "failed" for a transfer Google is happily holding open, as success the remaining chunks never go.
RESUME_INCOMPLETE = 308

#: A refresh token is good until Google says otherwise; an access token is not. This margin keeps a
#: token that expires mid-upload from being used at the end of it.
EXPIRY_MARGIN_SECONDS = 120


def log(*lines: str) -> None:  # pragma: no cover - console helper
    for line in lines:
        print(line)


@dataclass
class UploadResult:
    """What the channel did, in the vocabulary the ledger uses."""

    state: str
    ok: bool = False
    verified: bool = False
    video_id: str = ""
    url: str = ""
    privacy: str = "private"
    title: str = ""
    detail: str = ""
    error: str = ""
    quota_reported: str = NOT_EXPOSED
    file: str = ""
    size_bytes: int = 0
    chunks: int = 0
    seconds: float = 0.0
    upload_status: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    attempts: list[str] = field(default_factory=list)
    cost_inr: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": PLATFORM,
            "provider_id": PROVIDER_ID,
            "state": self.state,
            "ok": self.ok,
            "verified": self.verified,
            "video_id": self.video_id,
            "url": http.redact_url(self.url),
            "privacy": self.privacy,
            "title": self.title,
            "detail": self.detail,
            "error": self.error,
            "quota_reported": self.quota_reported,
            "file": self.file,
            "bytes": self.size_bytes,
            "chunks": self.chunks,
            "seconds": round(float(self.seconds), 3),
            "upload_status": self.upload_status,
            "checks": self.checks,
            "attempts": self.attempts,
            "cost_inr": 0.0,
        }


# --------------------------------------------------------------------------- the authorisation


def automation_allowed() -> bool:
    """Whether the catalogue still declares this route automatic.

    :mod:`lexbrief.distribute.ship` asks this before it lets a schedule reach the channel, and it is a
    real question rather than a formality: the free daily quota is the reason the route was declared
    automatic in the first place, and an owner who edits the catalogue to make youtube manual should
    find the scheduler honouring it. :func:`upload` does not repeat the check, because the declaration
    says the route *may* run and a rung that can only pass is noise. The case where it cannot is
    :func:`lexbrief.distribute.instagram.automation_allowed`, enforced inside that push itself.
    """
    return not spec_for(PROVIDER_ID).manual_only


def client_summary(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What the registered client looks like, with the values left out.

    ``client_id`` is public by design and is included because it is the thing an owner checks against
    their own console. ``client_secret`` is reported as present or absent only.
    """
    client = credentials.client_credentials(environ=environ)
    redirects = client.get("redirect_uris")
    return {
        "present": bool(client),
        "wrapper": str(client.get("_wrapper") or ""),
        "client_id": str(client.get("client_id") or ""),
        "has_secret": bool(str(client.get("client_secret") or "").strip()),
        "token_uri": credentials.token_uri(client),
        "redirect_uris": [str(u) for u in redirects] if isinstance(redirects, list) else [],
        "file": str((environ or dict(credentials._environ(None))).get(credentials.YT_CREDENTIALS_ENV, "")),
    }


def _loopback_host(client: Mapping[str, Any]) -> tuple[str, int]:
    """The first loopback redirect URI the owner registered, as ``(host, port)``, else ``("", 0)``.

    Only ``http`` loopback addresses qualify: a registered https or remote URI is not something this
    program can receive on, and pretending otherwise would send the owner's authorisation code somewhere
    it cannot come back from.
    """
    for entry in client.get("redirect_uris") or []:
        text = str(entry or "")
        parts = urllib.parse.urlsplit(text)
        host = (parts.hostname or "").lower()
        if parts.scheme == "http" and host in ("localhost", "127.0.0.1"):
            return (host, int(parts.port or 80))
    return ("", 0)


def _open_loopback(client: Mapping[str, Any]) -> tuple[HTTPServer, str]:
    """Bind a loopback listener and return it with the redirect URI that actually matches it.

    The URI and the socket are decided together, which is the whole point: a URI chosen from the client
    file and then a port obtained somewhere else can describe a listener that is not running, and the
    owner's browser would deliver the code to nothing.

    A registered port is used when it can be bound, because Google compares redirect URIs and an
    unregistered value is a ``redirect_uri_mismatch``. When it is taken by something else on this
    machine, an ephemeral port on ``127.0.0.1`` is used instead — installed-app clients accept any port on
    loopback, and a busy 8080 is an ordinary thing on a machine also running Ollama.
    """
    host, port = _loopback_host(client)
    attempts = [(host, port)] if host else []
    attempts.append(("127.0.0.1", 0))
    last_error: OSError | None = None
    for want_host, want_port in attempts:
        try:
            # Bound on the numeric address either way: "localhost" can resolve to ::1, and a listener on
            # the IPv4 side would then never see the browser's redirect.
            server = HTTPServer(("127.0.0.1", want_port), _Callback)
        except OSError as exc:
            last_error = exc
            continue
        server.timeout = 1.0
        bound = int(server.server_address[1])
        return server, f"http://{want_host or '127.0.0.1'}:{bound}"
    raise store.DistributionError(
        "no loopback port could be opened for the authorisation redirect"
        + (f" ({last_error})" if last_error else "")
        + "; nothing was sent to Google",
        kind="port_busy",
    )


def authorize_url(
    redirect_uri: str,
    *,
    state: str = "",
    environ: Mapping[str, str] | None = None,
) -> str:
    """The consent URL for the owner's browser. Nothing is fetched from it here."""
    client = credentials.client_credentials(environ=environ)
    client_id = str(client.get("client_id") or "")
    if not client_id:
        raise store.DistributionError(
            f"no OAuth client: set {credentials.YT_CREDENTIALS_ENV} to the JSON file Google Cloud "
            "downloaded for a Desktop app client",
            kind="needs_setup",
        )
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",  # without it there is no refresh token, so every week needs a browser
        "prompt": "consent",  # Google only hands a refresh token on an explicit consent
        "include_granted_scopes": "true",
        "state": state or _secrets.token_urlsafe(16),
    }
    return f"{CONSENT_URL}?{urllib.parse.urlencode(query)}"


def _state_of(url: str) -> tuple[str, str]:
    parts = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return (parts.get("code", [""])[0], parts.get("state", [""])[0])


class _Callback(BaseHTTPRequestHandler):
    """The loopback receiver for the owner's browser redirect. Serves one request, then the server stops."""

    #: Filled in by :func:`authorize`; a class attribute because ``HTTPServer`` builds the handler.
    outcome: dict[str, str] = {}
    expected_state: str = ""

    def do_GET(self) -> None:  # noqa: N802 - named by BaseHTTPRequestHandler
        code, state = _state_of(self.path)
        if state != self.expected_state:
            self._reply(400, "The state did not match, so nothing was accepted. Close this tab.")
            return
        if not code:
            self._reply(400, "No authorisation code arrived. Close this tab and try again.")
            return
        _Callback.outcome = {"code": code, "state": state}
        self._reply(200, "LexBrief has the authorisation. You can close this tab now.")

    def _reply(self, status: int, message: str) -> None:
        body = f"<html><body style='font:16px sans-serif'>{message}</body></html>".encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Silent: the owner's browser request has nothing to say that belongs in a log."""


def authorize(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    open_browser: Callable[[str], Any] | None = None,
    timeout: float = 300.0,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Wait for the owner's one-time browser consent, then store the tokens.

    The step cannot be done by code, so the function's job is to make it short and to record the
    result honestly: it binds a loopback port, prints (or opens) the consent URL, waits, exchanges the
    code at the endpoint the client file declares, and writes the tokens to the gitignored store. The
    authorisation code and every token are read at the moment of use and appear in no return value —
    the caller gets counts and state names.
    """
    client = credentials.client_credentials(environ=environ)
    if not client.get("client_id") or not client.get("client_secret"):
        raise store.DistributionError(
            f"{credentials.YT_CREDENTIALS_ENV} is not pointing at a Google Desktop app client with "
            "both an id and a secret",
            kind="needs_setup",
        )
    server, redirect_uri = _open_loopback(client)
    state = _secrets.token_urlsafe(16)
    url = authorize_url(redirect_uri, state=state, environ=environ)
    _Callback.outcome = {}
    _Callback.expected_state = state
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    log(
        "1. Open this address in your browser (it is the consent page, LexBrief never fetches it):",
        f"   {url}",
        f"2. Waiting for the redirect on {redirect_uri} for up to {timeout:.0f} seconds.",
    )
    if open_browser is not None:
        try:
            open_browser(url)
        except Exception as exc:  # a failed browser launch is not a failed authorisation
            log(f"   (could not open the browser: {type(exc).__name__}; the address above still works)")
    deadline = clock() + timeout
    try:
        while clock() < deadline and not _Callback.outcome:
            time.sleep(0.2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
    outcome = dict(_Callback.outcome or {})
    _Callback.outcome = {}
    if not outcome.get("code"):
        raise store.DistributionError(
            f"no authorisation code arrived within {timeout:.0f} seconds, so nothing was stored",
            kind="no_code",
        )
    secret = str(client.get("client_secret") or "")
    payload = {
        "code": outcome["code"],
        "client_id": str(client.get("client_id") or ""),
        "client_secret": secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        secrets=credentials.secret_values(settings=settings, environ=environ),
    )
    response = carrier.request(
        "POST",
        credentials.token_uri(client),
        body=urllib.parse.urlencode(payload).encode("utf-8"),
        content_type="application/x-www-form-urlencoded",
    )
    body = response.json() or {}
    if not response.ok or not str(body.get("refresh_token") or "").strip():
        raise store.DistributionError(
            "Google refused the exchange, so no authorisation was stored: "
            + (response.detail or f"it answered {response.status}"),
            kind="token_refused",
        )
    saved = store_tokens(
        settings,
        {
            "refresh_token": str(body["refresh_token"]),
            "access_token": str(body.get("access_token") or ""),
            "scopes": str(body.get("scope") or "").split(),
            "obtained_at": utc_now(),
            "expires_at": _expiry(body, clock=clock),
            "client_id": str(client.get("client_id") or ""),
        },
    )
    return {
        "stored": True,
        "path": str(saved),
        "scopes": list(body.get("scope", "").split()),
        "has_refresh_token": True,
        "quota_reported": response.header("x-ratelimit-remaining") or NOT_EXPOSED,
        "cost_inr": 0.0,
    }


def _expiry(payload: Mapping[str, Any], *, clock: Callable[[], float] = time.time) -> str:
    """The absolute moment an access token stops working, in the same UTC form as every other stamp.

    Google answers with a *lifetime* ("expires_in": 3599), which is only useful once it is anchored to
    a clock. Storing the absolute moment means a later process does not need to know when this response
    was read — and an empty string means the platform never said, which :func:`_expired` treats as
    "do not trust it", the honest reading of a token with no stated end.
    """
    try:
        seconds = float(payload.get("expires_in") or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds <= 0:
        return ""
    return datetime.fromtimestamp(clock() + seconds, timezone.utc).isoformat(timespec="seconds")


def store_tokens(settings: Settings, payload: Mapping[str, Any]) -> Path:
    """Write the authorisation into ``data/admin`` — the gitignored directory, and nowhere else."""
    return credentials.save_tokens(settings, PLATFORM, payload)


def _expired(stamp: str, *, clock: Callable[[], float] = time.time) -> bool:
    """Whether a stored access token has run out, with margin, or cannot be trusted about it.

    Parsing is done with an aware datetime rather than :func:`time.mktime`: the stamp is UTC, and
    reading it as local time would let a machine in +05:30 believe a token had four and a half hours
    of extra life and send it after Google had stopped accepting it.
    """
    text = str(stamp or "").strip()
    if not text:
        return True
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return True
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp() - EXPIRY_MARGIN_SECONDS <= clock()


def refresh_access_token(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
) -> str:
    """Trade the stored refresh token for a usable access token, and store the result.

    Returns the access token — the one value in this module that is handed back rather than reported,
    because the caller has to put it in a header. It is not returned by any other function, is not
    written to a row, and every string the transport produces has it removed.
    """
    stored = credentials.load_tokens(settings, PLATFORM)
    refresh = str(stored.get("refresh_token") or "").strip()
    if not refresh:
        raise store.DistributionError(
            "no stored authorisation: run scripts\\distribute.cmd youtube-authorize and approve the "
            "upload scope in your browser",
            kind="needs_setup",
        )
    client = credentials.client_credentials(environ=environ)
    if not client.get("client_id"):
        raise store.DistributionError(
            f"{credentials.YT_CREDENTIALS_ENV} is not set, so the refresh token has no client to "
            "present it to",
            kind="needs_setup",
        )
    payload = {
        "refresh_token": refresh,
        "client_id": str(client.get("client_id") or ""),
        "client_secret": str(client.get("client_secret") or ""),
        "grant_type": "refresh_token",
    }
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        secrets=credentials.secret_values(settings=settings, environ=environ),
    )
    response = carrier.request(
        "POST",
        credentials.token_uri(client),
        body=urllib.parse.urlencode(payload).encode("utf-8"),
        content_type="application/x-www-form-urlencoded",
    )
    body = response.json() or {}
    token = str(body.get("access_token") or "").strip()
    if not response.ok or not token:
        raise store.DistributionError(
            "Google refused the token refresh: "
            + (response.detail or f"it answered {response.status}")
            + ". If this is a revoked consent, run scripts\\distribute.cmd youtube-authorize again.",
            kind="token_refused",
        )
    merged = dict(stored)
    merged.update(
        {
            "access_token": token,
            "expires_at": _expiry(body, clock=clock),
            "refreshed_at": utc_now(),
        }
    )
    if body.get("refresh_token"):  # Google rarely rotates it; when it does, the new one wins
        merged["refresh_token"] = str(body["refresh_token"])
    store_tokens(settings, merged)
    return token


def current_access_token(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
) -> str:
    """A live access token: the stored one if it still has margin, otherwise a refreshed one."""
    stored = credentials.load_tokens(settings, PLATFORM)
    token = str(stored.get("access_token") or "").strip()
    if token and not _expired(str(stored.get("expires_at") or ""), clock=clock):
        return token
    return refresh_access_token(
        settings,
        conn=conn,
        environ=environ,
        carrier=carrier,
        clock=clock,
    )


# ------------------------------------------------------------------------------- the metadata


def video_file(
    settings: Settings,
    *,
    video: str = "",
    brief_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> Path:
    """The recording to upload, or the path that was configured but is not there.

    Order: an explicit argument, then ``LEXBRIEF_YT_VIDEO``, then a ``video.mp4`` inside the pack's own
    folder, then one at the root of the YouTube pack directory. The first candidate that exists wins;
    if none does, the returned path is the most specific one that was named, so the refusal can point
    at it rather than at a guess.

    The pack folder comes from the pack listing's own ``directory`` key, and the fallback from
    :func:`lexbrief.social.common.youtube_root` — both owned by the code that writes those folders. It
    is not derived from ``credentials.token_file``: the authorisation lives under ``data/admin`` and the
    media under ``data/social``, and walking between them by counting ``.parent`` calls is the kind of
    coupling that breaks the day someone moves one of the two.
    """
    env = dict(environ or {})
    explicit = str(video or "").strip() or str(env.get(VIDEO_ENV) or "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    from lexbrief.social.common import youtube_root

    pack = pack_for_brief(settings, brief_id, environ=env)
    named = str(pack.get("directory") or "").strip()
    if not named and str(env.get(PACK_ENV) or "").strip():
        # The owner named a pack that does not exist. Point at the folder they meant, rather than at a
        # different missing file that would make the refusal harder to read.
        named = str(youtube_root(settings) / str(env.get(PACK_ENV)).strip())
    if named:
        return Path(named) / "video.mp4"
    return youtube_root(settings) / "video.mp4"


def _packs(settings: Settings) -> list[dict[str, Any]]:
    """The generated weekly packs, newest first, read through the loader that owns their format.

    A half-written ``pack.json`` is skipped rather than raised on: an upload of a recording that exists
    should not fail because one unrelated pack was interrupted mid-write. The loader is the only thing
    that parses these files, so a format change shows up as a broken test here rather than as a
    silently empty video description.
    """
    try:
        from lexbrief.social import list_youtube_packs
    except ImportError:  # pragma: no cover - the package ships together
        return []
    out: list[dict[str, Any]] = []
    for entry in list_youtube_packs(settings) or []:
        if isinstance(entry, Mapping):
            out.append(dict(entry))
    return out


def pack_for_brief(
    settings: Settings, brief_id: str, *, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The weekly pack that covers this brief, or ``{}`` when no pack claims it.

    ``LEXBRIEF_YT_PACK`` picks one by name, which is what an owner wants when two packs cover the same
    story and only one of them is the recording being uploaded. A named pack that does not exist yields
    ``{}`` rather than a silent fall through to another one — the upload should then refuse on the file
    it was told to look for.

    The entries come from the listing, which reads each ``pack.json`` whole, so no second parse happens
    here and a format change is the pack module's problem to fix in one place.
    """
    wanted_pack = str(dict(environ or {}).get(PACK_ENV) or "").strip()
    packs = _packs(settings)
    if wanted_pack:
        for pack in packs:
            if str(pack.get("pack_name") or "") == wanted_pack:
                return pack
        return {}
    wanted = str(brief_id or "")
    if not wanted:
        return {}
    for pack in packs:
        if wanted in [str(b) for b in pack.get("source_brief_ids") or []]:
            return pack
    return {}


def metadata(
    settings: Settings,
    piece: pieces.Piece,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The video resource Google will be sent, built only from text this platform already has.

    The title comes from the owner's override, else the pack's first title option, else the brief's
    headline. The description is the pack's own, or the brief's headline plus its public URL when one
    is configured — never a paragraph invented for the platform. Cuts are reported in ``_notes``,
    because a truncated title with no note is a small lie that survives in the ledger.

    The underscore keys are this build's bookkeeping. :func:`_snippet_body` strips them, so what is
    sent and what is explained stay separable without a second copy of the data.
    """
    env = dict(environ or {})
    pack = pack_for_brief(settings, piece.brief_id, environ=env)
    options = [str(t) for t in pack.get("title_options") or [] if str(t).strip()]
    title = str(env.get(TITLE_ENV) or "").strip() or (options[0] if options else piece.title)
    notes: list[str] = []
    if len(title) > TITLE_LIMIT:
        notes.append(f"title cut from {len(title)} to {TITLE_LIMIT} characters")
        title = title[:TITLE_LIMIT].rstrip()
    if not title:
        notes.append("no title text exists for this brief, so none was invented")
    lines: list[str] = []
    description = str(pack.get("description") or "").strip()
    if description:
        lines.append(description)
    else:
        # The headline, plus the link below it. Not a paragraph written for the platform: a pack always
        # carries a description, so the fallback is the case where no generated text exists to quote.
        lines.append(piece.title)
    lines.extend(piece_source_urls(settings, piece, environ=env))
    sources = [str(b) for b in pack.get("source_brief_ids") or []]
    if len(sources) > 1:
        lines.append(f"\nThis week's brief covers {len(sources)} stories from Mohith's Brief.")
    body = "\n\n".join(line for line in lines if str(line).strip()).strip()
    if len(body) > DESCRIPTION_LIMIT:
        notes.append(f"description cut from {len(body)} to {DESCRIPTION_LIMIT} characters")
        body = body[:DESCRIPTION_LIMIT].rstrip()
    tags = [str(t).strip() for t in (pack.get("tags") or []) if str(t).strip()]
    joined = ", ".join(tags)
    while tags and len(joined) > TAGS_LIMIT:
        dropped = tags.pop()
        joined = ", ".join(tags)
        notes.append(f"tag '{dropped}' dropped to fit {TAGS_LIMIT} characters")
    privacy = str(env.get(PRIVACY_ENV) or "private").strip().lower()
    if privacy not in PRIVACIES:
        notes.append(f"{PRIVACY_ENV}={privacy!r} is not one of {', '.join(PRIVACIES)}, using private")
        privacy = "private"
    category = str(env.get(CATEGORY_ENV) or NEWS_CATEGORY_ID).strip()
    if not category.isdigit():
        notes.append(
            f"{CATEGORY_ENV}={category!r} is not a numeric category id, so Google's News & Politics "
            "id was used instead"
        )
        category = NEWS_CATEGORY_ID
    return {
        "title": title,
        "description": body,
        "tags": tags,
        "categoryId": category,
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
        "_notes": notes,
        "_pack": str(pack.get("pack_name") or ""),
        "_source": "override" if env.get(TITLE_ENV) else ("pack" if options else "headline"),
    }


def piece_source_urls(
    settings: Settings, piece: pieces.Piece, *, environ: Mapping[str, str] | None = None
) -> list[str]:
    """The site links for this piece, when a public origin is configured. Empty otherwise."""
    env = dict(environ or {})
    base = credentials.public_base(env)
    url = piece.target_url(str(base))
    return [url] if url else []


def plan(
    settings: Settings,
    *,
    brief_id: str = "",
    video: str = "",
    environ: Mapping[str, str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """What would be sent, measured from disk, without sending or authorising anything.

    With a ``conn`` and a shippable ``brief_id`` this also shows the title and description that
    :func:`metadata` would produce, so an owner can read the words before an upload costs them quota.
    Without one it says so — ``"metadata": {"available": false, "why": "…"}`` — rather than inventing a
    preview from a headline it has not been allowed to read.
    """
    env = dict(environ or {})
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    path = video_file(settings, video=video, brief_id=brief_id, environ=env)
    present = path.is_file()
    preview: dict[str, Any]
    if conn is None or not brief_id:
        preview = {
            "available": False,
            "why": "no database was given, so the brief's own text was not read",
        }
    else:
        try:
            piece = pieces.load(conn, brief_id)
        except store.DistributionError as exc:
            preview = {"available": False, "why": str(exc)}
        else:
            snippet = metadata(settings, piece, environ=env)
            preview = {
                "available": True,
                "title": snippet["title"],
                "title_from": snippet["_source"],
                "description_characters": len(str(snippet["description"])),
                "tags": list(snippet["tags"]),
                "privacy": snippet["privacyStatus"],
                "category": snippet["categoryId"],
                "notes": list(snippet["_notes"]),
                "pack": snippet["_pack"],
            }
    measured = path.stat().st_size if present else 0
    return {
        "platform": PLATFORM,
        "provider_id": PROVIDER_ID,
        "brief_id": brief_id,
        "ready": readiness.ready,
        "summary": readiness.summary,
        "setup_steps": readiness.setup_steps,
        "client": client_summary(env),
        "video": {
            "path": str(path),
            "exists": present,
            "bytes": measured,
            "content_type": http.content_type_for(path.name) if present else "",
            "chunk_bytes": CHUNK_BYTES,
            # Ceiling division, so a recording of exactly one chunk is reported as one request rather
            # than two. The number follows arithmetically from two measured values, and the chunk size
            # travels with it so a reader can check the division instead of taking it on trust.
            "chunks": -(-measured // CHUNK_BYTES) if present else 0,
        },
        "metadata": preview,
        "scopes": list(SCOPES),
        "cost_inr": 0.0,
    }


# ------------------------------------------------------------------------------- the upload


def _snippet_body(snippet: Mapping[str, Any]) -> dict[str, Any]:
    """The JSON Google expects, with this module's own bookkeeping keys removed.

    Only fields this build can actually stand behind are sent. ``snippet.selfDeclaredMadeForKids`` is
    the read-only copy of the same value in ``status``, so it appears once, where writing it belongs;
    ``publishAt`` is omitted rather than sent as ``null``, since scheduling is the owner's decision and
    an empty key is not a schedule.
    """
    data = {k: v for k, v in dict(snippet or {}).items() if not str(k).startswith("_")}
    status: dict[str, Any] = {
        "privacyStatus": str(data.get("privacyStatus") or "private"),
        "selfDeclaredMadeForKids": bool(data.get("selfDeclaredMadeForKids")),
    }
    publish_at = str(data.get("publishAt") or "").strip()
    if publish_at:
        status["publishAt"] = publish_at
    return {
        "snippet": {
            "title": str(data.get("title") or ""),
            "description": str(data.get("description") or ""),
            "tags": [str(t) for t in (data.get("tags") or [])],
            "categoryId": str(data.get("categoryId") or NEWS_CATEGORY_ID),
        },
        "status": status,
    }


def _upload_session(
    carrier: http.Transport,
    *,
    snippet: Mapping[str, Any],
    size: int,
    content_type: str,
    auth: Mapping[str, str],
) -> tuple[str, str, str]:
    """Open the resumable upload.

    Returns ``(session_url, video_id, reason)``. Only the first matters: Google's ``Location`` header is
    the URL the bytes go to, and this program sends them nowhere else. An id here is unusual — it
    normally arrives with the last chunk — so it is kept as a fallback, not a expectation.

    The refusal reason is returned rather than raised because an unauthenticated start (``401``, a
    consent the owner revoked) and a refused host are both facts the ladder reports as a row, not
    exceptions it throws at a command line.
    """
    headers = dict(auth)
    headers.update(
        {
            "X-Upload-Content-Type": content_type,
            "X-Upload-Content-Length": str(int(size)),
        }
    )
    response = carrier.json(
        "POST",
        f"{UPLOAD_URL}?{urllib.parse.urlencode({'uploadType': 'resumable', 'part': 'snippet,status'})}",
        payload=_snippet_body(snippet),
        headers=headers,
    )
    if not response.ok:
        return "", "", response.detail or f"the upload start answered {response.status}"
    session = str(response.header("location") or "").strip()
    if not session:
        return "", "", "Google accepted the start and returned no upload URL, so there was nothing to send to"
    body = response.json() or {}
    return session, str(body.get("id") or ""), ""


class _Chunks:
    """The byte phase of a resumable upload, kept apart so the ladder is testable without a socket.

    A chunked transfer has three answers, not two. ``308 Resume Incomplete`` means *keep going*, ``2xx``
    means *the resource is yours*, and anything else ends it. Reading 308 as success would report a video
    that was never finished; reading it as failure would abort every upload longer than one chunk. When a
    chunk does fail, ``acknowledged`` carries how many bytes the platform says it actually holds — the
    difference between "start the upload again" and "you lost 40 MB".
    """

    def __init__(
        self,
        carrier: http.Transport,
        *,
        chunk_bytes: int = CHUNK_BYTES,
        auth: Mapping[str, str] | None = None,
        sender: Callable[..., tuple[int, Mapping[str, str], bytes]] | None = None,
    ) -> None:
        self.carrier = carrier
        self.chunk_bytes = int(chunk_bytes)
        self.auth = dict(auth or {})
        self._sender = sender
        self.sent = 0
        self.acknowledged = 0
        self.chunks = 0
        self.statuses: list[int] = []
        self.final_body: dict[str, Any] = {}
        self.complete = False
        #: Whatever the platform last said about its own limits. Header-derived through
        #: :func:`lexbrief.distribute.http._quota_reported`, so this module never states a number for it.
        self.quota_reported = NOT_EXPOSED

    def _received(self, response: http.Response) -> int:
        """The high-water mark in a ``Range: bytes=0-n`` answer, which is the platform's own count."""
        text = response.header("range") or response.header("content-range") or ""
        tail = str(text).rpartition("-")[2]
        try:
            return int(tail) + 1
        except ValueError:
            return 0

    def _put(self, url: str, data: bytes, headers: dict[str, str]) -> http.Response:
        if self._sender is None:
            return self.carrier.request("PUT", url, body=data, headers=headers)
        status, response_headers, body = self._sender(url, self.chunks, len(data), data, headers)
        return http.Response(
            status=int(status or 0),
            body=bytes(body or b""),
            headers={str(k): str(v) for k, v in dict(response_headers or {}).items()},
            url=url,
        )

    def send(self, url: str, path: Path, size: int) -> tuple[bool, str]:
        """Stream ``path`` to ``url`` in ranges. ``(ok, detail)``; no chunk is held whole in memory."""
        if self.chunk_bytes % (256 * 1024):
            return False, "the chunk size must be a multiple of 256 KiB"
        if size <= 0:
            return False, "there are no bytes to send"
        offset = 0
        with path.open("rb") as handle:
            while offset < size:
                data = handle.read(self.chunk_bytes)
                if not data:
                    return False, (
                        f"{path.name} measures {size} bytes but only {offset} could be read, so the "
                        "upload was stopped short rather than sent incomplete"
                    )
                end = offset + len(data) - 1
                headers = dict(self.auth)
                headers.update(
                    {
                        "Content-Range": f"bytes {offset}-{end}/{size}",
                        "Content-Length": str(len(data)),
                    }
                )
                response = self._put(url, data, headers)
                self.chunks += 1
                self.statuses.append(int(response.status or 0))
                reported = http._quota_reported(response)
                if reported != NOT_EXPOSED:
                    self.quota_reported = reported
                if response.status == RESUME_INCOMPLETE:
                    self.acknowledged = max(self.acknowledged, self._received(response))
                    offset = end + 1
                    self.sent = offset
                    continue
                if not response.ok:
                    self.acknowledged = max(self.acknowledged, self._received(response))
                    return False, response.detail or (
                        f"the chunk starting at byte {offset} answered {response.status}"
                    )
                self.final_body = dict(response.json() or {})
                self.complete = True
                self.sent = end + 1
                self.acknowledged = self.sent
                if end + 1 < size:
                    return False, (
                        f"the platform closed the upload after {self.sent} of {size} bytes, so the "
                        "recording it holds is incomplete"
                    )
                return True, f"{self.chunks} chunk(s), {self.sent} bytes accepted"
        if self.chunks:
            return False, (
                f"the platform was still answering {RESUME_INCOMPLETE} after the last byte "
                f"({self.sent} of {size} sent), so it has not accepted the upload as complete"
            )
        return False, "no bytes were sent"


def upload(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    video: str = "",
    actor: str = "cli",
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    sender: Callable[..., tuple[int, Mapping[str, str], bytes]] | None = None,
    token_provider: Callable[[], str] | None = None,
    at: str = "",
    automatic: bool = False,
    chunk_bytes: int = CHUNK_BYTES,
    clock: Callable[[], float] = time.time,
) -> UploadResult:
    """Authorise, upload, and read the video back. Records every outcome, including the refusals.

    The ladder is the same one the website channel uses — owner's controls, then configuration, then
    the payload, then the platform — because the two rules that matter most here are "a pause stops
    everything" and "a row only says published when the platform said so".

    ``carrier``, ``sender``, ``token_provider`` and ``clock`` are the seams that let the whole ladder be
    walked in a test: the consent flow, the socket and the calendar are the three things a suite must not
    depend on. The clock is wall-clock rather than monotonic because it also answers "has this token
    expired", which is a question about the calendar.
    """
    stamp = at or utc_now()
    env = dict(environ or {})
    piece = pieces.load(conn, brief_id)
    attempts: list[str] = []
    secret_values = credentials.secret_values(settings=settings, environ=env)

    def settle(*, state: str, ok: bool = False, **kwargs: Any) -> UploadResult:
        # One more scrub before a word is stored or returned. The transport already redacts what *it*
        # read, but the strings arriving here also come from this module's own refusals and from
        # exceptions raised a layer down — a token quoted in any of them would otherwise land in the
        # ledger row and in the printed report, which is the one mistake this channel cannot take back.
        for key in ("detail", "error"):
            if kwargs.get(key):
                kwargs[key] = http.redact(kwargs[key], secrets=secret_values)
        if kwargs.get("checks"):
            kwargs["checks"] = [
                {**check, "detail": http.redact(check.get("detail"), secrets=secret_values)}
                if isinstance(check, Mapping)
                else check
                for check in kwargs["checks"]
            ]
        result = UploadResult(state=state, ok=ok, attempts=attempts, **kwargs)
        store.record(
            conn,
            platform=PLATFORM,
            brief_id=piece.brief_id,
            event_id=piece.event_id,
            item_id=piece.item_id,
            provider_id=PROVIDER_ID,
            state=state,
            url=result.url or None,
            external_id=result.video_id or None,
            package_path=result.file or str(Path(settings.social_root) / "youtube"),
            published_at=stamp if ok else "",
            verified=result.verified if ok else None,
            verify_detail=str(result.checks[-1].get("detail") or "") if result.checks else None,
            error=(result.error or None) if not ok else "",
            automatic=automatic,
            attempt=False,
            detail={
                "privacy": result.privacy,
                "title": result.title,
                "bytes": result.size_bytes,
                "chunks": result.chunks,
                "seconds": result.seconds,
                "upload_status": result.upload_status,
                "checks": result.checks,
                "actor": actor,
                "quota": result.quota_reported,
            },
            at=stamp,
        )
        return result

    def carrier_for() -> http.Transport:
        """A transport for this push: declared provider, guarded, and redacting what it records."""
        return http.Transport(
            provider_id=PROVIDER_ID,
            capability="publish",
            conn=conn,
            item_id=piece.item_id,
            secrets=secret_values,
        )

    # 1. The owner's controls.
    gate = controls.check(conn, PLATFORM)
    attempts.append("controls")
    if not gate["allowed"]:
        return settle(state="held", detail=controls.PAUSE_MESSAGE, error=f"held: {gate['why']}")

    # 2. Client, consent, and the automatic opt-in.
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    attempts.append("credentials")
    if not readiness.ready:
        return settle(
            state="deferred",
            detail=" ".join(readiness.setup_steps) or readiness.summary,
            error=readiness.summary,
        )
    if automatic and not gate["automatic"]:
        return settle(
            state="deferred",
            detail=(
                "youtube is configured but not opted in to automatic publishing. Turn it on with:"
                " scripts\\distribute.cmd auto --platform youtube --on --i-understand --reason \"...\""
            ),
            error="automatic publishing is not opted in for youtube",
        )

    # 3. The file. An upload of a missing file is not a publish; it is a lie with a status code.
    path = video_file(settings, video=video, brief_id=piece.brief_id, environ=env)
    attempts.append("payload")
    if not path.is_file():
        return settle(
            state="deferred",
            file=str(path),
            detail=(
                f"{path} is not a file on this machine. Record it, or point {VIDEO_ENV} at the "
                "recording, or assemble it with scripts\\video.cmd render. Nothing was uploaded."
            ),
            error="no video file to upload",
        )
    size = int(path.stat().st_size)
    if size <= 0:
        return settle(
            state="deferred",
            file=str(path),
            detail=f"{path.name} is empty, so uploading it would produce an empty video.",
            error="the video file is empty",
        )
    snippet = metadata(settings, piece, environ=env)
    # Once, here, so every row and every report in this push describes the same title and the same
    # visibility — including the refusals, where the reader needs to know what was nearly sent.
    title = str(snippet.get("title") or "")
    privacy = str(snippet.get("privacyStatus") or "private")
    if not title:
        return settle(
            state="deferred",
            file=str(path),
            size_bytes=size,
            detail=(
                "there is no title for this brief in the pack, the headline or the override, so "
                "nothing was sent rather than making one up."
            ),
            error="no honest title available",
        )

    content_type = http.content_type_for(path.name)
    if not content_type.startswith("video/"):
        # Not "is it unrecognised": a .txt resolves to text/plain quite happily, and sending it would
        # make Google reject the job for a reason the owner could have been told about before the call.
        return settle(
            state="deferred",
            file=str(path),
            size_bytes=size,
            privacy=privacy,
            title=title,
            detail=(
                f"{path.name} is {content_type}, and YouTube needs a video MIME type. Rename it or "
                "pass a .mp4 rather than uploading it as something it is not. Nothing was sent."
            ),
            error="the file type is not a recognised video",
        )

    # 4. A live access token, refreshed through the stored consent if needed. Everything after this
    #    line carries it: an unauthenticated upload start is a 401 that looks like a refusal to talk.
    attempts.append("authorisation")
    try:
        token = (
            token_provider()
            if token_provider
            else current_access_token(
                settings, conn=conn, environ=env, carrier=carrier_for(), clock=clock
            )
        )
    except store.DistributionError as exc:
        return settle(state="deferred", detail=str(exc), error=str(exc), file=str(path))
    except http.TransportError as exc:
        return settle(state="failed", detail=str(exc), error=str(exc), file=str(path))

    auth = http.bearer(token)
    main = carrier or carrier_for()
    # The bytes go on a copy of that transport with no connection attached. Everything about the request
    # stays the same — the guard, the redaction, an injected opener — but the chunk answers do not become
    # rows. A resumable upload answers ``308`` between chunks, which is neither an error nor a success:
    # seventy-five of them would bury the two calls an owner cares about and restate the provider's state
    # as failing during a transfer that is going fine. :func:`ledger_upload` writes one honest row for
    # the whole phase instead.
    stream = copy.copy(main)
    stream.conn = None
    stream.calls = []
    store.record(
        conn,
        platform=PLATFORM,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        provider_id=PROVIDER_ID,
        state="uploading",
        package_path=str(path),
        automatic=automatic,
        attempt=True,
        detail={
            "file": path.name,
            "bytes": size,
            "chunks_estimate": -(-size // max(1, chunk_bytes)),
            "privacy": snippet["privacyStatus"],
            "title": snippet["title"],
            "actor": actor,
        },
        at=stamp,
    )
    attempts.append("resumable start")
    started = clock()
    session, started_id, reason = _upload_session(
        main, snippet=snippet, size=size, content_type=content_type, auth=auth
    )
    if not session:
        return settle(
            state="failed",
            file=str(path),
            size_bytes=size,
            privacy=privacy,
            title=title,
            seconds=round(clock() - started, 3),
            detail=reason or "Google did not return an upload session URL",
            error="the upload session could not be opened",
        )

    attempts.append("bytes")
    chunks = _Chunks(stream, chunk_bytes=chunk_bytes, auth=auth, sender=sender)
    ok, note = chunks.send(session, path, size)
    seconds = round(clock() - started, 3)
    ledger_upload(
        conn,
        chunks=chunks,
        size=size,
        ok=ok,
        seconds=seconds,
        item_id=piece.item_id,
    )
    if not ok:
        return settle(
            state="failed",
            file=str(path),
            size_bytes=chunks.sent,
            chunks=chunks.chunks,
            seconds=seconds,
            privacy=privacy,
            title=title,
            detail=(
                f"the upload stopped part way: {note}. The platform says it holds "
                f"{chunks.acknowledged} of {size} bytes."
            ),
            error=f"the upload stopped after {chunks.chunks} chunk(s)",
        )

    # 5. The resource is whatever the closing answer named. A resumable upload ends with the video
    #    itself in that body; an id from the start is a fallback, and no id at all is a failure to
    #    report rather than a published row with an empty link.
    body = dict(chunks.final_body or {})
    video_id = str(body.get("id") or started_id or "").strip()
    if not video_id:
        return settle(
            state="failed",
            file=str(path),
            size_bytes=size,
            chunks=chunks.chunks,
            seconds=seconds,
            title=title,
            privacy=privacy,
            detail=(
                "the bytes were accepted but no video id came back, so nothing is claimed as "
                "published and nothing can be read back."
            ),
            error="no video id in the platform's answer",
        )
    url = f"https://www.youtube.com/watch?v={video_id}"
    attempts.append("read-back")
    check = verify_upload(
        conn,
        video_id,
        expect_title=title,
        expect_privacy=privacy,
        carrier=main,
        environ=env,
        settings=settings,
        auth=auth,
    )
    checks = [check]
    verified = bool(check.get("verified"))
    quota = check.get("quota_reported") or NOT_EXPOSED
    if verified:
        return settle(
            state="published",
            ok=True,
            verified=True,
            video_id=video_id,
            url=url,
            title=title,
            privacy=privacy,
            file=str(path),
            size_bytes=size,
            chunks=chunks.chunks,
            seconds=seconds,
            upload_status=str(check.get("upload_status") or ""),
            checks=checks,
            quota_reported=quota,
            detail=(
                f"uploaded as {privacy} and read back from the API: {check.get('detail')}"
                + (" (title was trimmed: " + "; ".join(snippet.get("_notes") or []) + ")"
                   if snippet.get("_notes") else "")
            ),
        )
    return settle(
        state="published",
        ok=True,
        verified=False,
        video_id=video_id,
        url=url,
        title=title,
        privacy=privacy,
        file=str(path),
        size_bytes=size,
        chunks=chunks.chunks,
        seconds=seconds,
        upload_status=str(check.get("upload_status") or ""),
        checks=checks,
        quota_reported=quota,
        detail=(
            "the bytes went up, but the read-back did not confirm it: "
            f"{check.get('detail') or 'no answer'}. Recorded as published, unverified."
        ),
        error="" if check.get("checked") else "the read-back could not be made",
    )


def ledger_upload(
    conn: sqlite3.Connection | None,
    *,
    chunks: _Chunks,
    size: int,
    ok: bool,
    seconds: float,
    item_id: str = "",
) -> None:
    """One ledger row for the byte phase, whatever the number of chunks.

    A row per 4 MiB chunk would bury the audit trail: an owner wants "the upload took 96 seconds and
    75 chunks", not seventy-five near-identical lines. The individual statuses are inside the detail, and
    the quota line is the platform's own header rather than an estimate of units — this module does not
    convert a header into a number it has not been given.

    ``conn=None`` is a real case: a dry run builds the same structures with nowhere to write them.
    """
    if conn is None:
        return
    ProviderRegistry(conn).record_call(
        CallOutcome(
            provider_id=PROVIDER_ID,
            status="ok" if ok else "error",
            seconds=seconds,
            capability="publish",
            item_id=item_id,
            quota_reported=chunks.quota_reported,
            detail=http.redact(
                f"resumable bytes: {chunks.chunks} chunk(s), {chunks.sent} of {size} sent, "
                f"{chunks.acknowledged} acknowledged, statuses "
                f"{', '.join(str(s) for s in chunks.statuses[:8])}"
                + ("…" if len(chunks.statuses) > 8 else "")
            )[:800],
            cost_inr=0.0,
        )
    )


def verify_upload(
    conn: sqlite3.Connection | None,
    video_id: str,
    *,
    expect_title: str = "",
    expect_privacy: str = "",
    carrier: http.Transport | None = None,
    environ: Mapping[str, str] | None = None,
    settings: Settings | None = None,
    auth: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Ask Google for the video's own status, and treat only its answer as proof.

    ``www.youtube.com`` is deliberately not fetched: the watch page is not on the publish allow-list,
    and an HTML page that happens to contain a title is weaker evidence than the API that owns the
    record. The read-back is the API's ``status`` and ``snippet.title`` for the id we were given.

    It needs the access token: a private video is invisible to an unauthenticated list call, which would
    answer with an empty ``items`` and make an honest "not verified" out of a successful upload.
    """
    wanted = str(video_id or "").strip()
    if not wanted:
        return {"checked": False, "verified": False, "detail": "no video id to read back"}
    if not dict(auth or {}):
        # Not "the API says nothing", which would be a wrong fact, but "the API was not asked", which is
        # the true one and the actionable one.
        return {
            "checked": False,
            "verified": False,
            "detail": "no access token was given, so the read-back was never attempted",
        }
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        secrets=credentials.secret_values(settings=settings, environ=environ),
    )
    query = urllib.parse.urlencode({"part": "snippet,status", "id": wanted, "maxResults": 1})
    response = carrier.json("GET", f"{VIDEOS_URL}?{query}", headers=dict(auth or {}))
    quota = http._quota_reported(response)
    if not response.ok:
        return {
            "checked": True,
            "verified": False,
            "status": int(response.status or 0),
            "detail": response.detail or f"the API answered {response.status}",
            "quota_reported": quota,
        }
    items = list((response.json() or {}).get("items") or [])
    if not items:
        return {
            "checked": True,
            "verified": False,
            "status": 200,
            "detail": (
                "the API returned no record for that id, so nothing is claimed as verified. An "
                "unauthenticated read of a private video looks exactly like this."
            ),
            "quota_reported": quota,
        }
    item = items[0] if isinstance(items[0], Mapping) else {}
    status = dict(item.get("status") or {})
    snippet = dict(item.get("snippet") or {})
    upload_status = str(status.get("uploadStatus") or "")
    privacy = str(status.get("privacyStatus") or "")
    title = " ".join(str(snippet.get("title") or "").split()).casefold()
    wanted_title = " ".join(str(expect_title or "").split()).casefold()
    matches = bool(wanted_title) and title == wanted_title
    asked_privately = str(expect_privacy or "").strip().lower()
    privacy_clashes = bool(asked_privately) and bool(privacy) and privacy != asked_privately
    # Three different reasons not to claim the page is live, kept apart because an owner acts on them
    # differently: still transcoding (wait), a title the API does not agree to (something else wrote this
    # record), a visibility that is not the one asked for (stop and look).
    if not upload_status:
        detail = (
            "the API returned a record for that id but says nothing about its upload status, so "
            "nothing is claimed as verified"
        )
        verified = False
    elif upload_status != "processed":
        detail = (
            f"the API says the video is still {upload_status}, so it is not live yet even though the "
            "bytes were accepted"
        )
        verified = False
    elif privacy_clashes:
        detail = (
            f"the API says the video is {upload_status} and {privacy}, not the {asked_privately} this "
            "build asked for, so it is not claimed as verified"
        )
        verified = False
    elif wanted_title and not matches:
        detail = (
            f"the API says the video is {upload_status}, but the title it holds is "
            f"{snippet.get('title')!r} rather than what this build sent, so it is not claimed as verified"
        )
        verified = False
    else:
        detail = (
            f"the API says the video is {upload_status}, {privacy}"
            + (", title matches" if matches else "")
        )
        verified = True
    return {
        "checked": True,
        "verified": verified,
        "status": 200,
        "upload_status": upload_status,
        "privacy": privacy,
        "title": str(snippet.get("title") or ""),
        "video_id": wanted,
        "detail": detail,
        "quota_reported": quota,
    }


def render_markdown(result: UploadResult | Mapping[str, Any]) -> list[str]:
    """One upload, described in the words the ledger stores."""
    data = result.as_dict() if isinstance(result, UploadResult) else dict(result or {})
    stored = data.get("detail") if isinstance(data.get("detail"), Mapping) else {}

    def pick(key: str, default: Any = None) -> Any:
        value = data.get(key, default)
        return stored.get(key, default) if value in (None, "", default) else value

    state = str(pick("state") or "")
    verified = bool(pick("verified_flag") or pick("verified"))
    out = state in store.OUT_STATES
    lines = [
        f"**youtube** — {state}"
        + (", verified" if out and verified else ", not verified" if out else "")
    ]
    if pick("video_id") or pick("external_id"):
        lines.append(f"- video id: {pick('video_id') or pick('external_id')}")
    if pick("url"):
        lines.append(f"- url: {pick('url')}")
    if pick("title"):
        lines.append(f"- title: {pick('title')}")
    if pick("privacy"):
        lines.append(
            f"- visibility: {pick('privacy')}"
            + (f" · processing: {pick('upload_status')}" if pick("upload_status") else "")
        )
    if pick("bytes"):
        lines.append(
            f"- payload: {pick('bytes')} bytes in {pick('chunks', 0)} chunk(s) over "
            f"{pick('seconds', 0)}s"
        )
    for check in pick("checks", []) or []:
        if isinstance(check, Mapping) and check.get("detail"):
            lines.append(f"- read-back: {check['detail']}")
    if pick("verify_detail"):
        lines.append(f"- last check: {pick('verify_detail')}")
    prose = data.get("detail") if isinstance(data.get("detail"), str) else ""
    if prose:
        lines.append(f"- {prose}")
    if pick("error"):
        lines.append(f"- {pick('error')}")
    quota = pick("quota") or pick("quota_reported") or ""
    if quota and quota != NOT_EXPOSED:
        lines.append(f"- quota as the provider reported it: {quota}")
    if state in store.STATE_MEANING and state != "published":
        lines.append(f"- meaning: {store.STATE_MEANING[state]}")
    lines.append(f"- attempts: {pick('attempts', 0)} · last: {pick('last_attempt_at') or '—'}")
    lines.append("- cost: 0.00 INR")
    return lines


def setup_steps(values: Mapping[str, Any] | None = None) -> list[str]:
    """What the owner does next, derived from the same readiness the adapters enforce."""
    data = dict(values or {})
    steps = list(data.get("setup_steps") or [])
    if not data.get("ready") and not steps:
        steps.append(
            f"Create a Google Cloud Desktop app client and set {credentials.YT_CREDENTIALS_ENV} to "
            "its JSON file (uploading costs nothing: the quota is a free daily allowance)."
        )
        steps.append(
            "Then run scripts\\distribute.cmd youtube-authorize and approve the upload scope once."
        )
    if data.get("ready") and not (data.get("video") or {}).get("exists"):
        steps.append(
            f"Put the recording where this channel can see it: set {VIDEO_ENV} to the file, or "
            "render it with scripts\\video.cmd render."
        )
    return steps
