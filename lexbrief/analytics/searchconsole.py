"""Search Console, and the offline exports that stand in for it until it is connected.

This is the only route in the platform that can answer a question the SEO studio cannot: what search
actually did with a page. :mod:`lexbrief.seo.studio` deliberately stores ``keyword_data`` and
``ranking_data`` as the string ``not_connected``, because every number it can produce on this machine
is a property of the text rather than of the world — and :func:`lexbrief.seo.studio.store` would reset
either field to that literal the moment a record was rebuilt. So this module does not write to
``seo_records`` at all. It writes *observations* — the platform's own numbers, per page, per query, per
day — into :mod:`lexbrief.analytics.store`, which is the table built to carry provenance.

Six rules, each of which is the reason some analytics tool is eventually wrong.

* **The write path decides the word, not the caller.** :func:`collect` records ``source="api"`` and
  :func:`import_file` records ``source="imported"``. Neither takes a ``source`` argument, so a
  hand-downloaded CSV cannot be entered as a platform answer, which is the exact failure
  ``docs/DATABASE_MIGRATION_PLAN.md`` names for this table.
* **A number Google did not state is not stored.** A row with clicks and impressions but no CTR
  yields no ``ctr`` observation; a missing column stays missing and is reported as such. Dividing two
  real numbers to produce a third is arithmetic, but it is *our* arithmetic printed under Google's
  name, and the store has no word for that.
* **Third-party estimates are refused by column name.** A file exported from any keyword tool arrives
  with ``Volume``, ``Difficulty``, ``KD`` or ``Rank`` columns. Those are one company's model of search
  demand, not a measurement of this site's, and this platform's §6 rule is that no such number is
  computed or stored anywhere. They are refused and the refusal is printed.
* **A row aggregated over a window is not stored under one day.** So every request asks for the
  ``date`` dimension first, and :func:`collect` refuses a window it cannot date. A weekly total
  written as Tuesday's number is the quietest way to invent a trend.
* **A page keeps its own address, whether or not it is one of ours.** :func:`page_to_item` matches a
  URL to a stored piece by the brief id inside the exported filename, then by the slug; a URL that
  matches nothing — a tag page, an article published before this database existed — is filed with the
  address as the row's only identity rather than attached to the nearest-looking article. Guessing
  would put a tag page's traffic under a brief, and every later report would read that as a fact about
  the brief. Two unmatchable URLs sharing one row is the other way the same number goes wrong, which is
  why the address is part of the key and not only of the printed detail.
* **The token is read at the moment of use and appears nowhere else.** It goes into one
  ``Authorization`` header; the values this machine holds are handed to the transport so that
  anything Google echoes back has them removed before it reaches a row.

Nothing here runs when it is not asked to. There is no schedule, no cache of a live token, and no
fallback number: with no credentials, :func:`readiness` says ``not_connected`` and prints the owner's
own step from the provider catalogue, and :func:`collect` raises rather than storing anything.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets as _secrets
import sqlite3
import tempfile
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from lexbrief.analytics import store
from lexbrief import privatefile
from lexbrief.config import Settings
from lexbrief.distribute import credentials, http
from lexbrief.providers.catalogue import spec_for
from lexbrief.storage.repo import utc_now

#: The declared route. :class:`lexbrief.distribute.http.Transport` refuses any other capability for
#: this id, which is what keeps an analytics adapter out of the publish allow-list and vice versa.
PROVIDER_ID = "search-console"

#: The platform every row is filed under. ``search`` is its own channel precisely because Search
#: Console reports *about* the website rather than being the website.
PLATFORM = "search"

API_VERSION = "webmasters/v3"
SITES_URL = f"https://www.googleapis.com/{API_VERSION}/sites"
QUERY_URL = f"https://www.googleapis.com/{API_VERSION}/sites/{{site}}/query"

#: Printed for the owner's browser; never fetched by this program. An installed application's consent
#: is a human action, and the read-only scope means the grant cannot publish or delete anything.
CONSENT_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPES = ("https://www.googleapis.com/auth/webmasters.readonly",)

GSC_CREDENTIALS_ENV = "LEXBRIEF_GSC_CREDENTIALS"
GSC_SITE_ENV = "LEXBRIEF_GSC_SITE"

#: Where the owner's own authorisation is kept, beside the YouTube one and inside the same gitignored
#: directory. Written by :func:`authorize`, read by :func:`access_token`, and never printed.
TOKEN_FILENAME = "search_console_oauth.json"

#: Search Analytics allows up to 25,000 rows per request against a documented 1,200 queries/minute and
#: 30M rows/day (developers.google.com/webmaster-tools/limits, read 2026-12-11). A week of this site's
#: queries is a few hundred rows; asking for the ceiling would only make one call slower on an 8 GB
#: machine that is also running a local model.
DEFAULT_ROW_LIMIT = 250
MAX_ROW_LIMIT = 2500

#: Google's own reporting delay. A window that includes the last two or three days returns real
#: numbers for a day that is still filling in, and a "CTR collapsed this week" conclusion drawn from
#: yesterday is an artefact of the pipeline rather than of the readers.
DATA_DELAY_DAYS = 3

#: Refresh a token this many seconds before Google says it dies, so a paging request cannot fail on
#: the boundary.
EXPIRY_MARGIN_SECONDS = 120

#: The four fields Search Console reports that this build has a metric for. Anything else Google adds
#: (e.g. ``appClicks``, ``newItems``) is ignored rather than filed under a name :data:`store.METRICS`
#: does not define.
API_METRICS: dict[str, str] = {
    "clicks": "clicks",
    "impressions": "impressions",
    "ctr": "ctr",
    "position": "position",
}

#: Column names that belong to a keyword tool rather than to Search Console. Present in a file means
#: those columns are reported and dropped: this platform stores the platform's numbers or nobody's.
ESTIMATE_COLUMNS = (
    "volume",
    "searchvolume",
    "searchesvolume",
    "keywordvolume",
    "estimatedvolume",
    "difficulty",
    "kd",
    "difficultyscore",
    "seodifficulty",
    "opportunity",
    "score",
    "rank",
    "serpposition",
    "serprank",
    "positionest",
    "estimatedclicks",
    "estimatedtraffic",
    "traffic",
    "cpc",
    "competition",
    "trend",
)

#: Header spellings this reader accepts for each field, after :func:`_header_key` has flattened them.
#: GSC's own export renames the first column per tab ("Top query", "Page", "Landing page", "Date"),
#: which is the only parsing a downloaded file really needs.
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "day": ("date", "day", "fulldate"),
    "query": ("query", "topquery", "searchquery", "queries", "term"),
    "page": ("page", "url", "landingpage", "fullurl", "address", "pages"),
    "clicks": ("clicks",),
    "impressions": ("impressions", "showings"),
    "ctr": ("ctr", "clickthruput", "clickthroughrate"),
    "position": ("position", "averageposition", "avgposition"),
}

_NOT_A_NUMBER = ("", "-", "—", "n/a", "na", "null", "none")

#: Dimension name as the API spells it → field name as this module and the store spell it. Only
#: ``date`` actually differs; the rest are listed so the table reads as the whole vocabulary.
_DIMENSION_FIELDS: dict[str, str] = {
    "date": "day",
    "day": "day",
    "page": "page",
    "query": "query",
    "terminal": "terminal",
}


# ------------------------------------------------------------------------------ what is configured


def _environ(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def _value(environ: Mapping[str, str], name: str) -> str:
    return str(environ.get(name, "") or "").strip()


def client(*, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The registered OAuth client description, or ``{}`` — the same shape rules as the YouTube file.

    Google downloads one JSON object wrapped in ``installed`` or ``web``. The wrapper is unwrapped and
    the values are returned for the *caller's use*, never for a report: readiness prints key names.
    """
    raw = _value(_environ(environ), GSC_CREDENTIALS_ENV)
    if not raw:
        return {}
    path = Path(raw)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    for wrapper in ("installed", "web"):
        inner = payload.get(wrapper)
        if isinstance(inner, dict):
            data = dict(inner)
            data["_wrapper"] = wrapper
            return data
    return {}


def client_state(*, environ: Mapping[str, str] | None = None) -> str:
    """Why there is no client, in the one sentence that tells the owner what to do about it.

    :func:`client` returns ``{}`` for four different situations, and a report that called all four
    "does not exist" would send an owner looking for a file that is sitting in front of them. The
    reason names the state; it never names a value from inside the file.
    """
    raw = _value(_environ(environ), GSC_CREDENTIALS_ENV)
    if not raw:
        return "not set"
    path = Path(raw)
    if not path.is_file():
        return f"{path.name} is not a file at the configured path"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return f"{path.name} is not readable as JSON"
    except OSError as exc:
        return f"{path.name} could not be read: {type(exc).__name__}"
    if not isinstance(payload, dict):
        return f"{path.name} holds {type(payload).__name__}, not Google's client object"
    for wrapper in ("installed", "web"):
        if isinstance(payload.get(wrapper), dict):
            return ""
    return f"{path.name} has no 'installed' or 'web' object in it — is it a client file at all?"


def token_path(settings: Settings) -> Path:
    """The gitignored file holding this owner's Search Console authorisation."""
    return (Path(settings.admin_root) / TOKEN_FILENAME).resolve()


def load_authorisation(settings: Settings) -> dict[str, Any]:
    """The stored tokens, or ``{}``. Contents are for the adapter and never for a report."""
    path = token_path(settings)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_authorisation(settings: Settings, payload: Mapping[str, Any]) -> Path:
    """Write the authorisation atomically. Nothing copies it anywhere else.

    The shape is :func:`lexbrief.distribute.credentials.save_tokens`'s — same directory, same
    :func:`lexbrief.privatefile.write_private` underneath — rather than a call into it, because
    that function resolves its path through the *publish* platform list and Search Console is
    not a publish channel: it never sends anything out.
    """
    clean = {str(key): value for key, value in dict(payload or {}).items()}
    if not clean:
        raise store.AnalyticsError(
            "refusing to write an empty Search Console authorisation", kind="needs_setup"
        )
    path = token_path(settings)
    privatefile.write_private_json(path, clean)
    return path


def property_id(*, environ: Mapping[str, str] | None = None) -> str:
    """The verified property to ask about — ``sc-domain:…`` or ``https://…`` — never guessed.

    An empty answer is not an error here: it is the state "the owner has not said which property", and
    :func:`readiness` turns it into the step they take next.
    """
    return _value(_environ(environ), GSC_SITE_ENV)


def readiness(
    *, settings: Settings | None = None, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """What Search Console needs, and whether it is here right now. Presence only, never a value.

    This does not go through :func:`lexbrief.distribute.credentials.check`, which is built around the
    publish channel list: ``search`` is not one of those platforms, and folding it in would let an
    analytics route inherit the publish capability's allow-list. The three rows below are the same
    *kind* of observation the publish side makes — set / not set, a file's wrapper, a token's scopes.
    """
    env = _environ(environ)
    hint = spec_for(PROVIDER_ID).setup_hint
    rows: list[dict[str, Any]] = []

    raw = _value(env, GSC_CREDENTIALS_ENV)
    inner = client(environ=env)
    why_absent = "" if inner else client_state(environ=env)
    have = [name for name in ("client_id", "client_secret", "token_uri") if inner.get(name)]
    rows.append(
        {
            "key": GSC_CREDENTIALS_ENV,
            "label": "Google OAuth client (Desktop app)",
            "present": bool(inner.get("client_id")),
            "detail": (
                f"{Path(raw).name} ({inner.get('_wrapper', '')}): {', '.join(have)}"
                if inner
                else why_absent
            ),
            "setup": (
                "Google Cloud Console → APIs & Services → enable 'Google Search Console API' → "
                "OAuth consent screen (External) → create a 'Desktop app' client, download the JSON "
                f"and set {GSC_CREDENTIALS_ENV} to its path. " + str(hint)
            ),
        }
    )

    authorised = load_authorisation(settings) if settings is not None else {}
    rows.append(
        {
            "key": "token_store",
            "label": "Owner's Search Console authorisation",
            "present": bool(str(authorised.get("refresh_token") or "").strip()),
            "detail": (
                TOKEN_FILENAME + " present — values never read into a report"
                if authorised
                else (
                    f"{TOKEN_FILENAME} not written yet"
                    if settings is not None
                    else "no data root to read the authorisation from"
                )
            ),
            "setup": "Run scripts\\analytics.cmd search-console --authorize and approve the "
            "read-only scope in your browser. It can read; it cannot publish or delete.",
        }
    )

    site = property_id(environ=env)
    rows.append(
        {
            "key": GSC_SITE_ENV,
            "label": "Verified property",
            "present": bool(site),
            "detail": site or "not set",
            # The property is echoed because it is not a secret — it is the site's own URL, which the
            # owner already publishes — and a report that hides it cannot explain a 403.
            "setup": f"Verify the site in Search Console, then set {GSC_SITE_ENV} to the property "
            "id exactly as it appears there: sc-domain:example.com or https://example.com.",
        }
    )

    missing = [row for row in rows if not row["present"]]
    return {
        "platform": PLATFORM,
        "provider_id": PROVIDER_ID,
        "capability": "analytics",
        "ready": not missing,
        "state": "connected" if not missing else "not_connected",
        "missing": [row["key"] for row in missing],
        "setup_steps": [row["setup"] for row in missing],
        "findings": rows,
        "cost_inr": 0.0,
        "documented_quota": spec_for(PROVIDER_ID).quota_documented,
        "summary": (
            "configured: impressions, clicks, CTR and average position can be read from the API"
            if not missing
            else "not_connected: missing " + ", ".join(row["key"] for row in missing)
        ),
    }


def secrets_for(
    settings: Settings | None = None, *, environ: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """The credential *values* to scrub, longest first, for this route only.

    :func:`lexbrief.distribute.credentials.secret_values` cannot see either of the two things that
    matter here: the client file behind ``LEXBRIEF_GSC_CREDENTIALS`` is not in the publish
    requirements, and neither is ``search_console_oauth.json``. A Google error body quotes the request
    it rejected, so a token that arrives in a message about a token has to be removed by someone who
    knows its value. It is consumed inside the same call that produced it and never returned onward.
    """
    env = _environ(environ)
    found: set[str] = set()

    def keep(raw: object) -> None:
        text = str(raw or "").strip()
        if len(text) >= credentials.MIN_SECRET_LENGTH:
            found.add(text)

    inner = client(environ=env)
    for key in credentials.SECRET_JSON_KEYS:
        keep(inner.get(key))
    if settings is not None:
        for key in credentials.SECRET_JSON_KEYS:
            keep(load_authorisation(settings).get(key))
    return tuple(sorted(found, key=len, reverse=True))


# ---------------------------------------------------------------------------- the consent, once


def authorize_url(redirect_uri: str, *, state: str = "", environ: Mapping[str, str] | None = None) -> str:
    """The consent URL for the owner's browser. Nothing in this program fetches it."""
    inner = client(environ=environ)
    client_id = str(inner.get("client_id") or "")
    if not client_id:
        raise store.AnalyticsError(
            f"no OAuth client: set {GSC_CREDENTIALS_ENV} to the JSON file Google Cloud downloaded "
            "for a Desktop app client",
            kind="needs_setup",
        )
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state or _secrets.token_urlsafe(16),
    }
    return f"{CONSENT_URL}?{urllib.parse.urlencode(query)}"


def _redirect_candidates(inner: Mapping[str, Any]) -> list[str]:
    """Loopback URIs the client file itself declares, then any port on 127.0.0.1.

    Google compares the redirect URI exactly, so a registered one is tried first; an installed-app
    client accepts any loopback port, which is the fallback that keeps working when 8080 is taken by
    Ollama or a browser.
    """
    out: list[str] = []
    for candidate in inner.get("redirect_uris") or ():
        text = str(candidate or "").strip().rstrip("/")
        if text.startswith("http://localhost") or text.startswith("http://127.0.0.1"):
            out.append(text)
    return out


class _Callback(BaseHTTPRequestHandler):
    """Receives the owner's browser redirect once, then the server stops. Silent by design."""

    outcome: dict[str, str] = {}
    expected_state: str = ""

    def do_GET(self) -> None:  # noqa: N802 - named by BaseHTTPRequestHandler
        parts = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        code = (parts.get("code") or [""])[0]
        state = (parts.get("state") or [""])[0]
        if state != self.expected_state:
            self._reply(400, "The state did not match, so nothing was accepted. Close this tab.")
            return
        if not code:
            self._reply(
                400,
                "Google returned no code — usually the property is not verified or the API is not "
                "enabled for this project. Close this tab and read the terminal.",
            )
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
        """No access log: the redirect query holds an authorisation code."""


def _bind(callback_port: int = 0) -> tuple[HTTPServer, str]:
    host, port = "127.0.0.1", int(callback_port or 0)
    server = HTTPServer((host, port), _Callback)
    bound = int(server.server_address[1])
    return server, f"http://{host}:{bound}"


def authorize(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    open_browser: Callable[[str], Any] | None = None,
    timeout: float = 300.0,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
    printer: Callable[..., Any] = print,
) -> dict[str, Any]:
    """Wait for the owner's one-time browser consent and store the resulting tokens.

    The step cannot be automated, so this function's whole job is to make it short and to record the
    outcome honestly. It returns counts and state names: no code, no access token and no refresh
    token appear in the returned mapping, in a row, or in anything the transport prints afterwards.
    """
    inner = client(environ=environ)
    if not inner.get("client_id") or not inner.get("client_secret"):
        raise store.AnalyticsError(
            f"{GSC_CREDENTIALS_ENV} is not pointing at a Google Desktop app client with both an id "
            "and a secret",
            kind="needs_setup",
        )
    registered = _redirect_candidates(inner)
    server, redirect_uri = _bind(int(urllib.parse.urlsplit(registered[0]).port or 0) if registered else 0)
    state = _secrets.token_urlsafe(16)
    url = authorize_url(redirect_uri, state=state, environ=environ)
    _Callback.outcome = {}
    _Callback.expected_state = state
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    printer("Open this address in your browser (the consent page; LexBrief never fetches it):")
    printer(f"   {url}")
    printer(f"Waiting for the redirect on {redirect_uri} for up to {timeout:.0f} seconds.")
    if open_browser is not None:
        try:
            open_browser(url)
        except Exception as exc:  # a browser that will not launch is not a failed consent
            printer(f"   (could not open the browser: {type(exc).__name__})")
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
        raise store.AnalyticsError(
            f"no authorisation code arrived within {timeout:.0f} seconds, so nothing was stored",
            kind="no_code",
        )
    body = {
        "code": outcome["code"],
        "client_id": str(inner.get("client_id") or ""),
        "client_secret": str(inner.get("client_secret") or ""),
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    reply = _token_request(
        settings, body, conn=conn, environ=environ, carrier=carrier, where="the consent exchange"
    )
    stored = {
        "refresh_token": str(reply.get("refresh_token") or ""),
        "access_token": str(reply.get("access_token") or ""),
        "expires_at": _expiry(reply, clock=clock),
        "scopes": reply.get("scope") or " ".join(SCOPES),
        "granted_at": utc_now(),
        "property": property_id(environ=environ),
    }
    if not stored["refresh_token"]:
        raise store.AnalyticsError(
            "Google answered the consent exchange without a refresh token, so this authorisation would "
            "expire within the hour and nothing was stored",
            kind="token_refused",
        )
    save_authorisation(settings, stored)
    # The file is named so the owner can find it, never by its contents — and a path outside the data
    # root falls back to the bare filename rather than raising in the middle of a success message.
    path = token_path(settings)
    root = Path(settings.data_root).parent
    label = (
        str(path.relative_to(root))
        if str(path).startswith(str(root) + os.sep) or str(path).startswith(str(root) + "/")
        else TOKEN_FILENAME
    )
    return {
        "stored_at": label,
        "has_refresh_token": True,
        "scopes": stored["scopes"],
        "expires_at": stored["expires_at"],
        "property": stored["property"] or "(not set)",
        "token_values_reported": False,
    }


# ---------------------------------------------------------------------------- the token, refreshed


def _token_request(
    settings: Settings,
    payload: Mapping[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    where: str = "the token endpoint",
) -> dict[str, Any]:
    """POST an OAuth form and return Google's JSON, refusing in one sentence if it is not a token."""
    inner = client(environ=environ)
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="analytics",
        conn=conn,
        secrets=secrets_for(settings, environ=environ),
    )
    response = carrier.request(
        "POST",
        credentials.token_uri(inner),
        body=urllib.parse.urlencode(dict(payload)).encode("utf-8"),
        content_type="application/x-www-form-urlencoded",
    )
    body = response.json() or {}
    if not isinstance(body, dict):
        body = {}
    if not response.ok or not str(body.get("access_token") or "").strip():
        raise store.AnalyticsError(
            f"Google refused {where}: "
            + (response.detail or f"it answered {response.status}")
            + f". If the consent was revoked, run search-console --authorize again.",
            kind="token_refused",
        )
    return body


def _expiry(reply: Mapping[str, Any], *, clock: Callable[[], float] = time.time) -> str:
    seconds = reply.get("expires_in")
    try:
        margin = float(seconds) if seconds is not None else 3600.0
    except (TypeError, ValueError):
        margin = 3600.0
    return datetime.fromtimestamp(clock() + max(0.0, margin), tz=timezone.utc).isoformat(
        timespec="seconds"
    )


def _expired(text: str, *, clock: Callable[[], float] = time.time) -> bool:
    if not str(text or "").strip():
        return True
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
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
    """Trade the stored refresh token for a live access token, and store the result.

    The returned string is the one value in this module handed back rather than reported, because a
    caller has to put it in a header. No other function returns it, no row holds it, and every string
    the transport produces has it removed.
    """
    stored = load_authorisation(settings)
    refresh = str(stored.get("refresh_token") or "").strip()
    if not refresh:
        raise store.AnalyticsError(
            f"no stored authorisation: run scripts\\analytics.cmd search-console --authorize and "
            "approve the read-only scope in your browser",
            kind="not_connected",
        )
    inner = client(environ=environ)
    if not inner.get("client_id"):
        raise store.AnalyticsError(
            f"{GSC_CREDENTIALS_ENV} is not set, so the refresh token has no client to present it to",
            kind="not_connected",
        )
    reply = _token_request(
        settings,
        {
            "refresh_token": refresh,
            "client_id": str(inner.get("client_id") or ""),
            "client_secret": str(inner.get("client_secret") or ""),
            "grant_type": "refresh_token",
        },
        conn=conn,
        environ=environ,
        carrier=carrier,
        where="the token refresh",
    )
    merged = dict(stored)
    merged.update(
        {
            "access_token": str(reply.get("access_token") or ""),
            "expires_at": _expiry(reply, clock=clock),
            "refreshed_at": utc_now(),
        }
    )
    if reply.get("refresh_token"):
        merged["refresh_token"] = str(reply["refresh_token"])
    save_authorisation(settings, merged)
    return str(merged["access_token"])


def access_token(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
) -> str:
    """A live access token: the stored one while it has margin, otherwise a refreshed one."""
    stored = load_authorisation(settings)
    token = str(stored.get("access_token") or "").strip()
    if token and not _expired(str(stored.get("expires_at") or ""), clock=clock):
        return token
    return refresh_access_token(
        settings, conn=conn, environ=environ, carrier=carrier, clock=clock
    )


# ----------------------------------------------------------------------------------- the API read


def default_window(today: str = "", *, days: int = 7) -> tuple[str, str]:
    """The last full ``days`` days that Google has finished reporting.

    Both ends are inside the delay window on purpose: asking for today returns real numbers for an
    incomplete day, and a report that reads them beside a finished Monday's produces a drop that only
    exists in the pipeline.
    """
    anchor = date.today()
    if str(today or "").strip():
        try:
            anchor = datetime.strptime(str(today).strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            anchor = date.today()
    end = anchor - timedelta(days=DATA_DELAY_DAYS)
    start = end - timedelta(days=max(1, int(days)) - 1)
    return start.isoformat(), end.isoformat()


def _site_for_url(site: str) -> str:
    """The property id, percent-encoded the way the REST path wants it.

    ``sc-domain:example.com`` has a colon in it, which is legal in a query but not in a path segment,
    so an unencoded site raises ``400`` for a reason that looks like a broken URL rather than a
    missing escape.
    """
    return urllib.parse.quote(str(site or "").strip(), safe="")


def build_request(
    *,
    day_from: str,
    day_to: str,
    dimensions: Sequence[str] = ("date", "page", "query"),
    row_limit: int = DEFAULT_ROW_LIMIT,
    page_filter: str = "",
    search_type: str = "",
) -> dict[str, Any]:
    """The Search Analytics query body, validated before anything is sent.

    ``date`` has to be one of the dimensions: without it Google aggregates the whole window into one
    row per page/query, and this build refuses to file a window total under a single day.
    """
    wanted = [str(name).strip().lower() for name in dimensions if str(name).strip()]
    allowed = ("date", "page", "query", "terminal", "searchAppearance")
    unknown = [name for name in wanted if name not in allowed]
    if unknown:
        raise store.AnalyticsError(
            f"Search Console dimensions this build asks for are date, page, query; got "
            f"{', '.join(unknown)}",
            kind="bad_dimension",
        )
    if "date" not in wanted:
        raise store.AnalyticsError(
            "a Search Console row needs a date dimension: Google's answer without one is a total for "
            "the whole window, and this store keeps numbers per day rather than pretending otherwise",
            kind="bad_dimension",
        )
    store.require_day(day_from)
    store.require_day(day_to)
    if day_from > day_to:
        raise store.AnalyticsError(
            f"window {day_from}..{day_to} runs backwards", kind="bad_window"
        )
    body: dict[str, Any] = {
        "startDate": day_from,
        "endDate": day_to,
        "dimensions": wanted,
        "rowLimit": max(1, min(int(row_limit or DEFAULT_ROW_LIMIT), MAX_ROW_LIMIT)),
        "startRow": 0,
    }
    if page_filter:
        body["dimensionFilterGroups"] = [
            {
                "filters": [
                    {
                        "dimension": "page",
                        "operator": "equals",
                        "expression": str(page_filter),
                    }
                ]
            }
        ]
    if search_type:
        body["searchType"] = str(search_type)
    return body


def rows(
    settings: Settings,
    *,
    day_from: str = "",
    day_to: str = "",
    days: int = 7,
    dimensions: Sequence[str] = ("date", "page", "query"),
    row_limit: int = DEFAULT_ROW_LIMIT,
    page_filter: str = "",
    search_type: str = "",
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    token: str = "",
) -> dict[str, Any]:
    """Ask Search Console one question and return its rows, unstored and unedited.

    Separated from :func:`collect` so a caller can look at what Google answered before anything is
    written, and so the shape of the answer is one function's job rather than two.
    """
    status = readiness(settings=settings, environ=environ)
    if not status["ready"]:
        raise store.AnalyticsError(
            "Search Console is not_connected on this machine: " + ", ".join(status["missing"])
            + ". Steps: " + " ".join(status["setup_steps"]),
            kind="not_connected",
        )
    body = build_request(
        day_from=day_from,
        day_to=day_to,
        dimensions=dimensions,
        row_limit=row_limit,
        page_filter=page_filter,
        search_type=search_type,
    )
    if not day_from or not day_to:
        start, end = default_window(days=days)
        body["startDate"] = body["startDate"] or start
        body["endDate"] = body["endDate"] or end
    # Read from the variable, not from a position in :func:`readiness`'s findings. Pointing at
    # ``findings[2]`` would silently turn a filename into a property id the day a fourth row is added,
    # and the request would then fail for a reason that looks like Google refusing the site.
    url = QUERY_URL.format(site=_site_for_url(property_id(environ=environ)))
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="analytics",
        conn=conn,
        secrets=secrets_for(settings, environ=environ),
    )
    bearer = token or access_token(
        settings, conn=conn, environ=environ, carrier=carrier
    )
    response = carrier.json("POST", url, payload=body, headers=http.bearer(bearer))
    payload = response.json() or {}
    if not response.ok:
        raise store.AnalyticsError(
            f"Search Console refused the query: {response.detail or f'HTTP {response.status}'}",
            kind="http_" + str(response.status or 0),
        )
    received = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(received, list):
        raise store.AnalyticsError(
            "Search Console answered without a rows list, so nothing can be recorded from it",
            kind="bad_response",
        )
    return {
        "dimensions": body["dimensions"],
        "window": (body["startDate"], body["endDate"]),
        "row_limit": body["rowLimit"],
        "requested_keys": body["dimensions"],
        "rows": [row for row in received if isinstance(row, dict)],
        "page_filter": page_filter,
        "endpoint": http.redact_url(url),
        "transport": carrier.summary(),
        "cost_inr": 0.0,
    }


# ------------------------------------------------------------------------ rows into observations


def page_to_item(conn: sqlite3.Connection, page: str) -> dict[str, Any]:
    """Which piece a Search Console page URL is, or an honest "not one of ours".

    The exports are published as ``{base}/brief/{day}-{slug}-{brief_id}.md``, so the brief id is
    inside the filename; failing that the slug is tried against ``content_items`` and ``seo_records``,
    which is how the SEO studio names the same page. A URL that matches nothing keeps its numbers —
    they are the platform's, about a page on the site — and is filed with no item and the URL itself as
    the row's only identity, rather than being attached to the nearest-looking article. Attaching by
    guess would put a tag page's traffic under one of the briefs and every report after it would read
    the mistake as a fact about that brief.
    """
    text = str(page or "").strip()
    if not text:
        return {"item_id": "", "brief_id": "", "matched": False, "how": "empty"}
    path = urllib.parse.urlsplit(text).path or text
    segment = urllib.parse.unquote(path.rstrip("/").rsplit("/", 1)[-1])
    stem = re.sub(r"\.(md|html?)$", "", segment, flags=re.I)
    found = re.search(r"(brf_[A-Za-z0-9_-]+)", stem)
    if found:
        row = conn.execute(
            "SELECT item_id, brief_id FROM content_items WHERE brief_id = ? LIMIT 1",
            (found.group(1),),
        ).fetchone()
        if row is not None:
            return {
                "item_id": str(row["item_id"] or ""),
                "brief_id": str(row["brief_id"] or ""),
                "matched": True,
                "how": "brief id in the exported filename",
            }
    # A page that names no brief id is tried as a slug, with and without the leading date the exporter
    # puts in front of it. Slug alone is the weaker match, which is why it is second and why a miss
    # still stores the numbers as a site row rather than attaching them to the nearest article.
    candidates = [stem]
    stripped = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", stem)
    if stripped != stem:
        candidates.append(stripped)
    for sql, how in (
        ("SELECT item_id, brief_id FROM content_items WHERE slug = ? LIMIT 1", "content slug"),
        (
            "SELECT item_id, '' AS brief_id FROM seo_records WHERE slug = ? LIMIT 1",
            "seo record slug",
        ),
    ):
        for candidate in candidates:
            row = conn.execute(sql, (candidate,)).fetchone()
            if row is not None and str(row["item_id"] or ""):
                return {
                    "item_id": str(row["item_id"]),
                    "brief_id": str(row["brief_id"] or ""),
                    "matched": True,
                    "how": how,
                }
    return {"item_id": "", "brief_id": "", "matched": False, "how": "no stored piece shares this path"}


def _number(value: object) -> float | None:
    """The float a field holds, or ``None`` for anything that is not a number.

    ``None`` means "this row does not state the metric", which is different from zero and is why the
    caller skips the field instead of storing 0. An empty cell in a GSC export is missing data; a 0 is
    a measurement.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number == number and number not in (float("inf"), float("-inf")) else None
    text = str(value).strip()
    if text.lower() in _NOT_A_NUMBER:
        return None
    try:
        return float(text.replace(",", "").replace("%", ""))
    except ValueError:
        return None


def _ctr_from_text(text: str) -> tuple[float, str]:
    """A CTR cell as a fraction, plus the sentence saying how it was read.

    Search Console's own CSV export writes the ratio as ``3.40%`` while its API returns ``0.034``. Both
    are Google's numbers; the difference is formatting, and the only honest way to keep them
    comparable is to convert and record that a conversion happened. A value above 1 without a percent
    sign is still a percent (a ratio cannot exceed 1), so it converts too; a bare ``1`` is left alone
    because a page with 100% CTR is possible.
    """
    clean = str(text or "").strip()
    if clean.endswith("%"):
        number = _number(clean)
        return ((number / 100.0) if number is not None else 0.0), "percent cell read as a fraction"
    number = _number(clean)
    if number is None:
        return 0.0, ""
    if number > 1.0:
        return number / 100.0, "value above 1 read as a percentage, since a ratio cannot exceed 1"
    return number, "stated as a fraction"


def observations_from_rows(
    conn: sqlite3.Connection,
    rows: Iterable[Mapping[str, Any]],
    *,
    source: str,
    origin: str,
    dimensions: Sequence[str] = ("date", "page", "query"),
    day: str = "",
    collected_at: str = "",
    provider_id: str = PROVIDER_ID,
) -> dict[str, Any]:
    """Turn platform-shaped rows into store rows. Pure apart from the page→item lookup.

    Takes ``source`` as a keyword because this is the one place the word is decided, and both public
    entry points pass a literal. ``_readable`` holds the refusals — a row with no date, a metric name
    nobody declared, a page that maps to no piece — each with its reason, so an owner can see what a
    file did *not* store instead of trusting that nothing went missing.
    """
    store.require_source(source)
    keys = [str(name).strip().lower() for name in dimensions]
    # Google spells the date dimension ``date``; this store spells the same fact ``day``. The mapping
    # is done once, here, so a ``keys`` list from the API lands in the field the rest of the loop
    # reads instead of into an unused ``date`` entry that made every API row look dateless.
    fields = [_DIMENSION_FIELDS.get(name, name) for name in keys]
    wanted = [name for name in ("clicks", "impressions", "ctr", "position")]
    payload: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    unmapped = 0
    for position, row in enumerate(rows, start=1):
        values = dict(row or {})
        key_list = values.get("keys")
        named = _named_fields(values)
        if isinstance(key_list, (list, tuple)):
            for offset, value in enumerate(key_list):
                if offset < len(fields):
                    named[fields[offset]] = str(value or "")
        day_text = str(named.get("day") or day or "").strip()[:10]
        page = str(named.get("page") or "").strip()
        query = str(named.get("query") or "").strip()
        if not day_text:
            skipped.append(
                {
                    "row": position,
                    "kind": "bad_day",
                    "detail": (
                        "no date: the row carries no date dimension and no --day was given, and this"
                        " store keeps numbers per day rather than guessing one"
                    ),
                }
            )
            continue
        where = page_to_item(conn, page) if page else {"item_id": "", "brief_id": "", "matched": False}
        if page and not where.get("matched"):
            unmapped += 1
        stated = _stated_metrics(values)
        if not stated:
            skipped.append(
                {
                    "row": position,
                    "kind": "no_metric",
                    "detail": (
                        "states none of "
                        + ", ".join(wanted)
                        + "; a row with only keys is not a number this table can hold"
                    ),
                }
            )
            continue
        for metric, raw in stated:
            if metric == "ctr":
                value, how = _ctr_from_text(str(raw))
                read_as = how
            else:
                value = _number(raw)
                read_as = "stated"
                if value is None:
                    skipped.append(
                        {
                            "row": position,
                            "kind": "bad_value",
                            "detail": f"{metric}: {raw!r} is not a number, so it is not stored",
                        }
                    )
                    continue
            record: dict[str, Any] = {
                "day": day_text,
                "metric": metric,
                "value": value,
                "source": source,
                "platform": PLATFORM,
                "item_id": str(where.get("item_id") or ""),
                "brief_id": str(where.get("brief_id") or ""),
                "term": query,
                # The address goes to the store as part of the row's identity, not only as detail:
                # two pages this database cannot name are two facts, and without the column the
                # second one's numbers would quietly replace the first one's.
                "page": page,
                "provider_id": provider_id,
                "origin": origin,
                "collected_at": collected_at or utc_now(),
                "observed_at": f"{day_text}T00:00:00+00:00",
                "detail": {
                    "page": page,
                    "mapped_to_item": bool(where.get("matched")),
                    "mapping": str(where.get("how") or ""),
                    "keys": named,
                    "read_as": read_as,
                    "source_row": position,
                },
            }
            payload.append(record)
    return {
        "records": payload,
        "skipped": skipped,
        "unmapped_pages": unmapped,
        "fields_read": sorted({str(key) for entry in payload for key in (entry["detail"]["keys"] or {})}),
    }


def _named_fields(values: Mapping[str, Any]) -> dict[str, str]:
    """The dimension cells of a row that already names its columns.

    Only ``day``, ``page`` and ``query`` come back: the remaining aliases exist so a metric column
    spelled ``Search Volume`` is recognised, and a dimension set must not inherit them.
    """
    named: dict[str, str] = {}
    for name in ("date", "day", "page", "query"):
        if values.get(name) not in (None, ""):
            key = "day" if name == "date" else name
            named.setdefault(key, str(values.get(name)))
    for alias, targets in FIELD_ALIASES.items():
        for target in targets:
            if target in [str(k).lower() for k in values] and alias not in named:
                found = next(
                    value for key, value in values.items() if str(key).lower() == target
                )
                if found not in (None, ""):
                    named[alias] = str(found)
    return {key: value for key, value in named.items() if key in ("day", "page", "query")}


def _stated_metrics(values: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """Only the metrics this row actually states, in a fixed order.

    A column that is absent yields nothing rather than zero. That is the whole of the second rule in
    this module's docstring, expressed as a loop.
    """
    lowered = {str(key).lower(): value for key, value in dict(values or {}).items()}
    out: list[tuple[str, Any]] = []
    for field in ("clicks", "impressions", "ctr", "position"):
        metric = API_METRICS[field]
        for alias in FIELD_ALIASES[field]:
            if alias in lowered and lowered[alias] not in (None, ""):
                out.append((metric, lowered[alias]))
                break
    return out


# ---------------------------------------------------------------------------------- the write path


def collect(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    day_from: str = "",
    day_to: str = "",
    days: int = 7,
    page_filter: str = "",
    row_limit: int = DEFAULT_ROW_LIMIT,
    totals: bool = True,
    queries: bool = True,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Read a window from Search Console and store what it states, tagged ``api``.

    Two requests, not one: ``date+page`` gives the platform's total per piece, and ``date+page+query``
    gives each query's share of it. They are different facts and :mod:`lexbrief.analytics.store` keeps
    them apart (:data:`~lexbrief.analytics.store.TERM_MEANING` says why) — so the adapter asks for both
    and stores both rather than making one answer do the other's job.
    """
    status = readiness(settings=settings, environ=environ)
    if not status["ready"]:
        raise store.AnalyticsError(
            "Search Console is not_connected on this machine: " + ", ".join(status["missing"])
            + ". Steps: " + " ".join(status["setup_steps"])
            + " — or export the numbers yourself and run search-console --import <file>.",
            kind="not_connected",
        )
    start, end = (day_from, day_to) if day_from and day_to else default_window(days=days)
    outcome: dict[str, Any] = {
        "window": (start, end),
        "state": "api",
        "source": "api",
        "requests": [],
        "stored": {"created": 0, "updated": 0, "refused": []},
        "unmapped_pages": 0,
        "cost_inr": 0.0,
    }
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="analytics",
        conn=conn,
        secrets=secrets_for(settings, environ=environ),
    )
    bearer = access_token(settings, conn=conn, environ=environ, carrier=carrier, clock=clock)
    for dimensions, active in ((("date", "page"), totals), (("date", "page", "query"), queries)):
        if not active:
            continue
        answered = rows(
            settings,
            day_from=start,
            day_to=end,
            dimensions=dimensions,
            row_limit=row_limit,
            page_filter=page_filter,
            conn=conn,
            environ=environ,
            carrier=carrier,
            token=bearer,
        )
        prepared = observations_from_rows(
            conn,
            answered["rows"],
            source="api",
            origin=answered["endpoint"],
            dimensions=dimensions,
        )
        written = store.record_many(conn, prepared["records"])
        outcome["stored"]["created"] += int(written["created"])
        outcome["stored"]["updated"] += int(written["updated"])
        outcome["stored"]["refused"].extend(written["refused"])
        outcome["stored"]["refused"].extend(prepared["skipped"])
        outcome["unmapped_pages"] += int(prepared["unmapped_pages"])
        outcome["requests"].append(
            {
                "dimensions": list(dimensions),
                "rows_returned": len(answered["rows"]),
                "metrics_stored": len(prepared["records"]),
                "skipped": len(prepared["skipped"]),
                "endpoint": answered["endpoint"],
            }
        )
    outcome["transport"] = carrier.summary()
    outcome["n"] = outcome["stored"]["created"] + outcome["stored"]["updated"]
    outcome["note"] = (
        "every number here is Google's own, per page and per query, for the stated window; a metric "
        "Google did not state was not stored"
    )
    return outcome


def properties(
    settings: Settings,
    *,
    conn: sqlite3.Connection | None = None,
    environ: Mapping[str, str] | None = None,
    carrier: http.Transport | None = None,
) -> dict[str, Any]:
    """The properties this authorisation can see — Google's answer, not a config file's.

    Worth one request: ``403`` from a query usually means the property string is not the one that was
    verified, and this lists what to put in ``LEXBRIEF_GSC_SITE`` instead of leaving the owner guessing.
    """
    inner = client(environ=environ)
    if not inner.get("client_id"):
        raise store.AnalyticsError(
            f"{GSC_SITE_ENV} and the API both need {GSC_CREDENTIALS_ENV} first", kind="not_connected"
        )
    carrier = carrier or http.Transport(
        provider_id=PROVIDER_ID,
        capability="analytics",
        conn=conn,
        secrets=secrets_for(settings, environ=environ),
    )
    bearer = access_token(settings, conn=conn, environ=environ, carrier=carrier)
    response = carrier.request("GET", SITES_URL, headers=http.bearer(bearer))
    if not response.ok:
        raise store.AnalyticsError(
            f"Search Console refused the site list: {response.detail or f'HTTP {response.status}'}",
            kind="http_" + str(response.status or 0),
        )
    payload = response.json() or {}
    entries = payload.get("siteEntry") if isinstance(payload, dict) else None
    sites = [
        {
            "site_url": str(entry.get("siteUrl") or ""),
            "permission_level": str(entry.get("permissionLevel") or ""),
        }
        for entry in (entries or [])
        if isinstance(entry, dict)
    ]
    return {
        "sites": sites,
        "configured": property_id(environ=environ),
        "matches_one": any(site["site_url"] == property_id(environ=environ) for site in sites),
        "transport": carrier.summary(),
        "cost_inr": 0.0,
    }


# -------------------------------------------------------------------------------- offline imports


def _header_key(text: object) -> str:
    """A column header flattened enough that ``'Top Query '` and ``'top_query'`` are the same word."""
    return re.sub(r"[^a-z0-9]", "", str(text or "").strip().lower())


def classify_columns(headers: Sequence[str]) -> dict[str, Any]:
    """Which field each header of an export means, and which columns are refused.

    Returned rather than applied so the report can print the mapping: a reader who sees "12 rows
    stored" should be able to check *from which column*, because the ambiguity in a downloaded file is
    real (``Position`` in a GSC export and ``Position`` in a keyword tool are not the same number).
    """
    mapping: dict[str, str] = {}
    refused: list[str] = []
    unknown: list[str] = []
    for index, header in enumerate(headers):
        flat = _header_key(header)
        if not flat:
            continue
        if flat in ESTIMATE_COLUMNS:
            refused.append(str(header))
            continue
        hit = ""
        for field, aliases in FIELD_ALIASES.items():
            if flat in aliases:
                hit = field
                break
        if hit:
            mapping.setdefault(hit, str(header))
        else:
            unknown.append(str(header))
    return {"mapping": mapping, "refused": refused, "unrecognised": unknown}


def _read_table(text: str, *, suffix: str = "") -> tuple[list[str], list[dict[str, str]]]:
    """Header row and dict rows from a CSV/TSV, with the delimiter taken from the file itself.

    A GSC export is comma-separated with quoted fields; the same table copied out of a terminal is
    tab-separated. One ``csv.Sniffer`` call covers both, and a file that is neither is reported as
    unreadable rather than parsed as something hopeful.
    """
    sample = text[:8192]
    delimiter = ","
    if suffix in (".tsv", ".tab"):
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = "," if "," in sample else "\t"
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows_list = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not rows_list:
        return [], []
    headers = [str(cell).strip() for cell in rows_list[0]]
    out = [
        dict(zip(headers, row + [""] * (len(headers) - len(row))))
        for row in rows_list[1:]
    ]
    return headers, out


def parse_export(path: Path, *, day: str = "") -> dict[str, Any]:
    """Read one downloaded export into rows, without touching a database.

    Accepts the three shapes an owner can realistically hand over: Search Console's own CSV, a JSON
    file containing a saved API response, and a JSON list of objects somebody wrote themselves. Every
    row keeps the fields the file stated — nothing is filled in — and a column named as a third-party
    estimate is removed from the rows rather than carried into the preview.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise store.AnalyticsError(
            f"{file_path} is not a file I can read", kind="missing_file"
        )
    try:
        text = file_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise store.AnalyticsError(f"{file_path.name}: {exc}", kind="unreadable") from exc
    suffix = file_path.suffix.lower()
    notes: list[str] = []
    rows_in: list[dict[str, Any]] = []
    headers: list[str] = []
    dimensions: list[str] = []
    refused: list[str] = []
    try:
        payload = json.loads(text) if suffix in (".json", "") or text.lstrip()[:1] in "[{" else None
    except ValueError:
        payload = None
    if payload is not None and suffix != ".csv":
        rows_in, dimensions, notes = _json_rows(payload, file_path.name, notes)
        estimate_keys = _flat(ESTIMATE_COLUMNS)
        refused = [
            key
            for key in sorted({name for row in rows_in for name in row})
            if _header_key(key) in estimate_keys
        ]
    else:
        headers, table = _read_table(text, suffix=suffix)
        if not headers:
            raise store.AnalyticsError(
                f"{file_path.name} has no rows; nothing was read from it", kind="empty_file"
            )
        wanted = classify_columns(headers)
        refused = wanted["refused"]
        mapping = wanted["mapping"]
        dimensions = [
            name for name in ("day", "page", "query") if mapping.get(name)
        ]
        estimate_keys = _flat(ESTIMATE_COLUMNS)
        for raw in table:
            entry: dict[str, Any] = dict(raw)
            for field, header in mapping.items():
                entry[field] = str(raw.get(header, "")).strip()
            rows_in.append(entry)
        notes.append(
            "columns read: "
            + (", ".join(f"{field}←{header}" for field, header in mapping.items()) or "none")
        )
        if wanted["unrecognised"]:
            notes.append(
                "columns this reader did not recognise and stored nothing from: "
                + ", ".join(wanted["unrecognised"])
            )
    # One filter for every shape a file can arrive in, rather than one per branch: an estimate column
    # has to be dropped whether the file was CSV or JSON, or the promise is only kept for the shape
    # that happens to be checked. Values, not just metric names, are what disappears here.
    rows_in = [
        {key: value for key, value in row.items() if _header_key(key) not in estimate_keys}
        for row in rows_in
    ]
    if refused:
        notes.append(
            "refused as third-party estimates rather than Search Console's own numbers: "
            + ", ".join(refused)
            + ". This platform stores impressions, clicks, CTR and average position, and no "
            "volume, difficulty or ranking figure that a model produced."
        )
    return {
        "path": str(file_path),
        "kind": "json" if not headers else "csv",
        "columns": headers or sorted({key for row in rows_in for key in row}),
        "dimensions": dimensions,
        "default_day": day,
        "rows": rows_in,
        "refused_columns": refused,
        "notes": notes,
        "row_count": len(rows_in),
    }


def _flat(names: Iterable[str]) -> set[str]:
    return {_header_key(name) for name in names}


def _json_rows(
    payload: Any, name: str, notes: list[str]
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Rows out of a JSON file, whether it is a saved API response or a plain list of objects."""
    body = payload
    if isinstance(body, dict) and isinstance(body.get("rows"), list):
        declared = body.get("dimensions") or body.get("rowKeys")
        raw_rows = [entry for entry in body["rows"] if isinstance(entry, dict)]
        dimensions = [str(item) for item in declared] if isinstance(declared, (list, tuple)) else []
        if not dimensions and raw_rows:
            dimensions = _guess_dimensions(raw_rows[0].get("keys") or [])
            if dimensions:
                notes.append(
                    f"{name} saved an API response without its dimensions, so each key position was "
                    "read as: " + ", ".join(dimensions)
                )
        out: list[dict[str, Any]] = []
        for entry in raw_rows:
            row = dict(entry)
            keys = entry.get("keys") or []
            for offset, value in enumerate(keys):
                if offset < len(dimensions):
                    row[dimensions[offset]] = str(value or "")
            out.append(row)
        return out, dimensions, notes
    if isinstance(body, dict) and isinstance(body.get("queries"), list):
        notes.append(f"{name}: a Search Console 'queries' export, read row by row")
        rows_list = [entry for entry in body["queries"] if isinstance(entry, dict)]
        return rows_list, [], notes
    if isinstance(body, list):
        return [entry for entry in body if isinstance(entry, dict)], [], notes
    raise store.AnalyticsError(
        f"{name} is JSON but not a rows list, an API response or a list of objects, so no row in it "
        "has a shape this reader can store",
        kind="bad_shape",
    )


def _guess_dimensions(keys: Sequence[Any]) -> list[str]:
    """Classify key positions by the shape of their own values — and say that is what happened.

    A date looks like ``2026-12-08``, a page starts with ``http`` or ``/``, and anything else is a
    query. The alternative is to refuse every hand-saved API response, which would throw away the real
    numbers an owner went to the console to download.
    """
    out: list[str] = []
    for value in keys:
        text = str(value or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
            out.append("date")
        elif text.startswith(("http://", "https://", "/")):
            out.append("page")
        else:
            out.append("query")
    return out


def _why_nothing(prepared: Mapping[str, Any], parsed: Mapping[str, Any]) -> str:
    """Why an import stored nothing, taken from the refusals that actually happened.

    An import comes back empty for several different reasons — the file named no metric, every row lacked
    a date, or the numbers all arrived for pieces this database has never seen — and one confident
    sentence about the first case sends an owner re-exporting a file that was already correct. So the
    kinds are counted off ``skipped`` and the first refusal is quoted, which is the same evidence the
    table below the note prints.
    """
    skipped = [entry for entry in (prepared.get("skipped") or []) if isinstance(entry, Mapping)]
    if not skipped:
        rows = int(parsed.get("row_count") or 0)
        return (
            f"{rows} row(s) read, none of them stating a metric this store keeps"
            if rows
            else "the file held no data rows"
        )
    kinds: dict[str, int] = {}
    for entry in skipped:
        key = str(entry.get("kind") or "unknown")
        kinds[key] = kinds.get(key, 0) + 1
    tally = ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items()))
    example = str(skipped[0].get("detail") or "").strip()
    return f"{len(skipped)} row(s) refused ({tally}); for instance: {example[:150]}"


def import_file(
    conn: sqlite3.Connection,
    path: Path,
    *,
    day: str = "",
    dry_run: bool = False,
    collected_at: str = "",
    origin_label: str = "",
) -> dict[str, Any]:
    """Store a downloaded export, always as ``imported``, and report what it refused.

    There is no ``source`` argument. That is the point: the file came out of a console a person
    clicked, so it is an owner-supplied export even when the console was showing Google's own numbers,
    and a report has to be able to tell the two apart. ``dry_run`` reads and maps everything and
    writes nothing, which is how an owner checks a file's columns before a database sees it.
    """
    if day:
        store.require_day(day)
    parsed = parse_export(Path(path), day=day)
    origin = str(origin_label or parsed["path"])
    prepared = observations_from_rows(
        conn,
        parsed["rows"],
        source="imported",
        # The label, not the scratch path: a paste lives in a temporary directory that is gone by the
        # time anyone reads the row, so recording that path would trace a number back to nothing.
        origin=origin,
        # An empty list would default to page+query, which is right for a file that named no
        # dimension: the day still comes from ``day=`` and a row without either is refused below.
        dimensions=parsed["dimensions"] or ("page", "query"),
        day=day,
        collected_at=collected_at,
        provider_id=PROVIDER_ID,
    )
    out: dict[str, Any] = {
        "path": parsed["path"],
        "origin": origin,
        "kind": parsed["kind"],
        "file_rows": parsed["row_count"],
        "source": "imported",
        "columns": parsed["columns"],
        "dimensions": parsed["dimensions"],
        "refused_columns": parsed["refused_columns"],
        "notes": parsed["notes"],
        "metric_rows_ready": len(prepared["records"]),
        "skipped": prepared["skipped"],
        "unmapped_pages": prepared["unmapped_pages"],
        "dry_run": bool(dry_run),
        "stored": {"created": 0, "updated": 0, "refused": []},
        "cost_inr": 0.0,
    }
    if dry_run:
        out["note"] = "read and mapped only: nothing was written"
        return out
    written = store.record_many(conn, prepared["records"])
    out["stored"] = {
        "created": written["created"],
        "updated": written["updated"],
        "refused": written["refused"] + prepared["skipped"],
    }
    out["n"] = written["created"] + written["updated"]
    out["note"] = (
        "every number here was typed or exported by the owner; none of it is a platform answer"
        if out["n"]
        # The refusals are listed beside this note, so the sentence names whichever reason actually
        # applied. "no metric this build recognises" over rows refused for a bad day or an unmatched
        # piece is the kind of confident wrong explanation that sends an owner re-exporting a good file.
        else f"nothing was stored: {_why_nothing(prepared, parsed)}"
    )
    return out


def import_text(
    conn: sqlite3.Connection,
    text: str,
    *,
    name: str = "clipboard.csv",
    day: str = "",
    dry_run: bool = False,
    collected_at: str = "",
) -> dict[str, Any]:
    """The same read as :func:`import_file`, for text already in memory.

    Exists because the useful owner gesture is "copy the table out of the console, paste it here", and
    a path is not part of that. The ``name`` still lands in ``origin`` so a row can be traced to where
    it came from.

    The scratch file goes in the system temporary directory rather than the working directory: this
    project's tree must stay free of files that hold a site's traffic table, and a paste that dies
    midway would otherwise leave one behind in the repository.
    """
    safe_name = Path(str(name or "clipboard.csv")).name or "clipboard.csv"
    with tempfile.TemporaryDirectory(prefix="lexbrief-analytics-") as workdir:
        path = Path(workdir) / safe_name
        path.write_text(text, encoding="utf-8")
        return import_file(
            conn,
            path,
            day=day,
            dry_run=dry_run,
            collected_at=collected_at,
            origin_label=str(name or "clipboard.csv"),
        )


# ------------------------------------------------------------------------------- what is stored now


def summary(
    conn: sqlite3.Connection,
    *,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What Search Console data exists on this machine, and whether any of it is Google's answer.

    ``environ`` is passed straight to :func:`readiness`. Without it a caller who built its own
    :class:`~lexbrief.config.Settings` — which is what the CLI and every test do — would be shown the
    connection state of whatever the ambient process happened to export, and "not_connected" next to a
    directory of rows reads as though the owner's credentials had been lost.
    """
    coverage = store.coverage(conn).get(PLATFORM, {})
    out = {
        "platform": PLATFORM,
        "rows": int(coverage.get("rows") or 0),
        "reported": int(coverage.get("reported") or 0),
        "query_rows": int(coverage.get("query_rows") or 0),
        "urls": int(coverage.get("urls") or 0),
        # Rows that name an address no piece here matches: the part of an import that is true but
        # unusable for a per-article report, so a summary that omitted it would overstate coverage.
        "unattributed": int(coverage.get("unattributed") or 0),
        "last_day": str(coverage.get("last_day") or ""),
        "state": str(coverage.get("state") or "no data"),
        "metrics": sorted(
            {
                str(row["metric"])
                for row in conn.execute(
                    "SELECT DISTINCT metric FROM analytics_observations WHERE platform = ?",
                    (PLATFORM,),
                ).fetchall()
            }
        ),
        "connection": (
            readiness(settings=settings, environ=environ)["state"]
            if settings is not None
            else "not_checked"
        ),
        "window": default_window(),
        "documented_delay_days": DATA_DELAY_DAYS,
    }
    out["worth_a_recommendation"] = out["reported"] > 0
    return out


# ------------------------------------------------------------------------------------ printing


def render_readiness(status: Mapping[str, Any]) -> list[str]:
    """The connection report: three rows, then the owner's next step in their own words."""
    data = dict(status or {})
    lines = [
        f"Search Console ({data.get('provider_id', PROVIDER_ID)}, capability "
        f"{data.get('capability', 'analytics')}): {data.get('summary', '')}"
    ]
    for finding in data.get("findings") or []:
        mark = "ok    " if finding.get("present") else "missing"
        lines.append(
            f"  [{mark}] {finding.get('label')} ({finding.get('key')}) — {finding.get('detail')}"
        )
    steps = list(data.get("setup_steps") or [])
    if steps:
        lines.append("")
        lines.append("To connect it:")
        lines.extend(f"  → {step}" for step in steps)
    else:
        lines.append("")
        lines.append("  Nothing to configure: the three rows above are all present.")
    lines.append(
        f"  Quota as documented: {data.get('documented_quota', '')} — a cost of ₹0, and this build"
        " never stores a number Google did not state."
    )
    return lines


def render_export(outcome: Mapping[str, Any]) -> list[str]:
    """Lines for one import or one collected window, including everything it refused."""
    data = dict(outcome or {})
    head = (
        f"{data.get('path', 'search console')} — {data.get('file_rows', data.get('n', 0))} file rows"
        if data.get("path")
        else f"window {data.get('window', ('', ''))[0]}..{data.get('window', ('', ''))[1]}"
    )
    lines = [f"{head}  [source: {data.get('source', '')}]"]
    stored = dict(data.get("stored") or {})
    if data.get("requests"):
        for entry in data["requests"]:
            lines.append(
                f"  {', '.join(entry['dimensions'])}: {entry['rows_returned']} row(s) back,"
                f" {entry['metrics_stored']} metric(s) stored"
            )
    lines.append(
        f"  stored {stored.get('created', 0)} new, {stored.get('updated', 0)} updated"
        + (", nothing written (read-only run)" if data.get("dry_run") else "")
        + f"; {data.get('unmapped_pages', 0)} page(s) matched no stored piece"
    )
    refused = list(stored.get("refused") or [])
    if refused:
        lines.append(f"  refused {len(refused)}:")
        for entry in refused[:8]:
            lines.append(f"    row {entry.get('row')} [{entry.get('kind')}] {entry.get('detail')}")
        if len(refused) > 8:
            lines.append(f"    … and {len(refused) - 8} more")
    for note in data.get("notes") or []:
        lines.append(f"  note: {note}")
    if data.get("note"):
        lines.append(f"  {data['note']}")
    return lines


def render_summary(data: Mapping[str, Any]) -> list[str]:
    """The three sentences an owner needs before asking for a report: what exists, whose numbers, when."""
    out = dict(data or {})
    lines = [
        f"search: {out.get('rows', 0)} observation(s), {out.get('reported', 0)} of them Google's own"
        f" answer, {out.get('query_rows', 0)} per-query",
        f"  {out.get('urls', 0)} distinct address(es) named, {out.get('unattributed', 0)} row(s)"
        " on no stored piece",
        f"  newest day {out.get('last_day') or '—'}; metrics {', '.join(out.get('metrics') or []) or '—'}",
        f"  api connection: {out.get('connection', 'not_checked')}; suggested window"
        f" {out.get('window', ('', ''))[0]}..{out.get('window', ('', ''))[1]}"
        f" (Google reports {out.get('documented_delay_days', DATA_DELAY_DAYS)} days late)",
    ]
    if int(out.get("unattributed") or 0):
        # A number about a URL that matches nothing is real but unusable for a per-article report, and
        # a summary that counted it among the rows would overstate how much of the site is understood.
        lines.append(
            "  Those rows are the platform's numbers about pages this database has no piece for — a tag"
            " page, or a brief rejected before it was stored. They are kept and they are true; they just"
            " cannot be attributed, so a per-piece report skips them."
        )
    if not out.get("worth_a_recommendation"):
        lines.append(
            "  No recommendation should be made on this channel yet: nothing here is the platform's"
            " own number, so a ranking would be an ordering of guesses."
        )
    return lines
