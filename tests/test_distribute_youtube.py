"""Tests for :mod:`lexbrief.distribute.youtube`.

Uploading a video is the one publish in this package that costs the owner something real — a day's worth
of free quota — and the one whose setup cannot be finished by code. So the promises these tests hold are
mostly about not pretending:

1. **A consent nobody gave is reported, not faked.** No client file, or no stored authorisation, is
   ``deferred`` with the owner's next command in the detail. Nothing is sent, and the program never
   fetches the consent page itself.
2. **A credential is never written down.** The client secret, the refresh token and the access token
   appear in no result, no row, no ledger line — including when Google puts one in its own error text.
3. **The bytes go up in ranges, and 308 means keep going.** A resumable upload is neither success nor
   failure between chunks; the loop has to know the difference, and the byte phase is one ledger row
   rather than one per chunk.
4. **The id and the proof come from the platform.** No video id means no published row; a row only says
   verified when the API's own record agrees on the title *and* the visibility.
5. **The words are LexBrief's words.** Title and description come from the pack, the headline or an
   owner's override, with every cut reported. ``private`` is the default and only the owner widens it.
6. **One push is one attempt**, and nothing on this path can cost anything.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import controls, credentials, http, pieces, store, youtube
from lexbrief.providers.catalogue import NOT_EXPOSED
from lexbrief.providers.registry import ProviderRegistry
from lexbrief.storage.repo import connect

HEADLINE = "Supreme Court hears the first AI liability case"
CLIENT_ID = "1234567890-abcdef.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-a_fake_client_secret_value"
REFRESH = "1//0fake-refresh-token-value-long-enough"
ACCESS = "ya29.faked-access-token-value-long-enough"
CODE = "4/0real-authorisation-code-value"
SITE = "https://mohiths-brief.pages.dev"
VIDEO_ID = "dQw_fake_video_id"
SESSION = f"https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc123"
STAMP = "2026-12-12T09:00:00+00:00"
SECRETS = (CLIENT_SECRET, REFRESH, ACCESS, CODE)
SMALL = 256 * 1024


def _json(body):
    """A request body read back as the JSON it was, or ``None`` when it is a chunk of video."""
    try:
        parsed = json.loads((body or b"").decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    """An empty v5 database with the catalogue synced, so quota and state have rows to land on."""
    connection = connect(":memory:")
    ProviderRegistry(connection).sync()
    yield connection
    connection.close()


@pytest.fixture()
def client(settings):
    """A Desktop-app client file of the shape Google Cloud actually downloads."""
    path = settings.data_root / "client_secret.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": CLIENT_ID,
                    "client_secret": CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def env(client):
    return {"LEXBRIEF_YT_CREDENTIALS": str(client), "LEXBRIEF_PUBLIC_BASE_URL": SITE}


@pytest.fixture()
def authorized(settings):
    """The one thing code cannot do for the owner: the consent they gave in a browser."""
    path = youtube.store_tokens(
        settings,
        {
            "refresh_token": REFRESH,
            "scopes": list(youtube.SCOPES),
            "obtained_at": STAMP,
            "client_id": CLIENT_ID,
        },
    )
    assert path == credentials.token_file(settings, "youtube")
    return path


def add_brief(conn, brief_id, *, review="approved", publish="pending", headline=HEADLINE):
    event = f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-12', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, body,"
        " review_status, publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, 'Body.', ?, ?, ?, 588, ?, ?)",
        (
            brief_id,
            event,
            headline,
            review,
            publish,
            STAMP if publish == "published" else "",
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


@pytest.fixture()
def brief(conn):
    return add_brief(conn, "brf_y1")


class FakeGoogle:
    """The Data API's three endpoints, answering the way the documentation says they do.

    Every knob a test needs is an attribute, so a case reads as the answer it is describing rather than
    as a nested lambda. ``seen`` records what arrived, which is how the assertions check that an
    ``Authorization`` header was on every call and that the ranges were contiguous.
    """

    def __init__(self) -> None:
        self.require_auth = True
        self.start = (200, {"location": SESSION, "x-youtube-quota-remaining": "9900"}, b"{}")
        self.interim = (308, {"range": "bytes=0-0", "x-youtube-quota-remaining": "9900"}, b"")
        self.final = (
            201,
            {"content-type": "application/json", "x-youtube-quota-remaining": "9899"},
            json.dumps({"id": VIDEO_ID, "status": {"uploadStatus": "uploaded"}}).encode(),
        )
        self.no_id_on_final = False
        self.read_back = None
        self.fail_chunk = None
        self.fail_with = (500, {}, b"{}")
        self.seen: list[dict] = []
        self.size = 0
        self.bodies: list[int] = []

    def record(self, url, method, headers, body=b""):
        lower = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
        self.seen.append(
            {
                "method": method,
                "url": str(url),
                "auth": lower.get("authorization", ""),
                "range": lower.get("content-range", ""),
                "headers": lower,
                "bytes": len(body or b""),
                "json": _json(body),
            }
        )
        if self.require_auth and not lower.get("authorization", "").startswith("Bearer "):
            return (
                401,
                {"content-type": "application/json"},
                json.dumps({"error": {"message": f"Invalid Credentials, token {ACCESS}"}}).encode(),
            )
        return None

    def body(self) -> bytes:
        return b"".join(b"X" * n for n in self.bodies)

    def __call__(self, url, method, body, headers, timeout):
        refused = self.record(url, method, headers, body or b"")
        if refused is not None:
            return refused
        if method == "POST" and "uploadType=resumable" in str(url):
            return self.start
        if method == "PUT":
            lower = {str(k).lower(): v for k, v in dict(headers or {}).items()}
            spec = str(lower.get("content-range", "")).split(" ", 1)[1]  # "0-262143/263168"
            span, _, total_text = spec.partition("/")
            start_text, _, end_text = span.partition("-")
            start, end, total = int(start_text), int(end_text), int(total_text)
            self.bodies.append(end - start + 1)
            if self.fail_chunk is not None and len(self.bodies) - 1 == self.fail_chunk:
                return self.fail_with
            if end + 1 < total:
                return (
                    self.interim[0],
                    {**self.interim[1], "range": f"bytes=0-{end}"},
                    self.interim[2],
                )
            if self.no_id_on_final:
                return (201, {"content-type": "application/json"}, b'{"kind": "youtube#video"}')
            return self.final
        if method == "GET" and str(url).startswith(youtube.VIDEOS_URL):
            return self.read_back or (
                200,
                {"content-type": "application/json", "x-youtube-quota-remaining": "9899"},
                json.dumps(
                    {
                        "items": [
                            {
                                "id": VIDEO_ID,
                                "snippet": {"title": HEADLINE},
                                "status": {
                                    "uploadStatus": "processed",
                                    "privacyStatus": "private",
                                },
                            }
                        ]
                    }
                ).encode(),
            )
        return 404, {}, b"not found"

    def methods(self):
        return [entry["method"] for entry in self.seen]

    def ranges(self):
        return [entry["range"] for entry in self.seen if entry["range"]]


@pytest.fixture()
def google():
    return FakeGoogle()


def carrier(conn, google, *, secrets=(), ledger=True):
    return http.Transport(
        provider_id=youtube.PROVIDER_ID,
        capability="publish",
        conn=conn if ledger else None,
        opener=google,
        secrets=tuple(secrets) or SECRETS,
    )


def push(conn, settings, *, env=None, google=None, brief_id="brf_y1", token=ACCESS, **kw):
    """One upload through the whole ladder, with the three things a suite must not depend on supplied.

    ``token`` stands for the consent flow (the browser step is tested on its own), ``google`` for the
    platform, and the chunk size is set to a real 256 KiB so a small fixture file still takes two
    requests and the ranges can be read back.
    """
    kw.setdefault("token_provider", (lambda: token) if token else None)
    return youtube.upload(
        conn,
        settings,
        brief_id=brief_id,
        environ=dict(env or {}),
        carrier=carrier(conn, google) if google is not None else None,
        chunk_bytes=SMALL,
        **kw,
    )


@pytest.fixture()
def recording(settings, tmp_path):
    """A pack folder with a recording in it, written the way the social pack writer writes one."""
    folder = Path(settings.social_root) / "youtube" / "week-2026-50"
    (folder / "ready").mkdir(parents=True, exist_ok=True)
    (folder / "pack.json").write_text(
        json.dumps(
            {
                "source_brief_ids": ["brf_y1", "brf_other"],
                "title_options": [HEADLINE, "A second option"],
                "description": "This week on Mohith's Brief: the AI liability hearing.",
                "tags": ["supremecourt", "ailiability"],
                "created_at": STAMP,
            }
        ),
        encoding="utf-8",
    )
    media = folder / "video.mp4"
    media.write_bytes(b"A" * (SMALL + 1024))
    return media


# -------------------------------------------------------------------------------------------- setup


def test_a_client_file_is_described_without_being_copied(settings, client, env):
    """The summary is panel material, so it may say which app this is and not what its secret is."""
    summary = youtube.client_summary(env)
    assert summary["present"] is True
    assert summary["wrapper"] == "installed"
    assert summary["client_id"] == CLIENT_ID
    assert summary["has_secret"] is True
    assert summary["token_uri"] == "https://oauth2.googleapis.com/token"
    assert summary["redirect_uris"] == ["http://localhost"]
    assert summary["file"] == str(client)
    assert CLIENT_SECRET not in json.dumps(summary)


def test_no_client_at_all_is_still_a_description_rather_than_an_error():
    summary = youtube.client_summary({})
    assert summary == {
        "present": False,
        "wrapper": "",
        "client_id": "",
        "has_secret": False,
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [],
        "file": "",
    }


def test_the_consent_url_asks_for_exactly_the_upload_scope(env):
    """One scope, offline, explicit consent: the minimum that can produce a refresh token."""
    url = youtube.authorize_url("http://localhost:8090", state="st-9", environ=env)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert urllib.parse.urlsplit(url).netloc == "accounts.google.com"
    assert query["scope"] == " ".join(youtube.SCOPES)
    assert query["access_type"] == "offline"
    assert query["prompt"] == "consent"
    assert query["redirect_uri"] == "http://localhost:8090"
    assert query["state"] == "st-9"
    assert query["client_id"] == CLIENT_ID
    assert CLIENT_SECRET not in url


def test_the_consent_page_is_never_fetched(client, env, monkeypatch):
    """A machine cannot approve anything, so this module must not even open that connection."""
    def no_socket(*args, **kwargs):  # noqa: ANN001 - the point is that it is never called
        raise AssertionError("the consent page was contacted")

    monkeypatch.setattr(http, "_urlopen", no_socket)
    monkeypatch.setattr(http, "Transport", lambda **kw: http.Transport(**{**kw, "opener": no_socket}))
    url = youtube.authorize_url("http://localhost:8090", environ=env)
    assert url.startswith("https://accounts.google.com/")


def test_an_authorisation_url_needs_a_client_and_says_which_variable():
    with pytest.raises(store.DistributionError) as excinfo:
        youtube.authorize_url("http://localhost:8090", environ={})
    assert "LEXBRIEF_YT_CREDENTIALS" in str(excinfo.value)
    assert excinfo.value.kind == "needs_setup"


def test_the_listener_is_loopback_and_only_loopback(client, env):
    """An owner's mistake in the client file must not turn the code redirect into a remote host."""
    assert youtube._loopback_host({"redirect_uris": ["http://localhost"]}) == ("localhost", 80)
    assert youtube._loopback_host({"redirect_uris": ["http://127.0.0.1:8123"]}) == ("127.0.0.1", 8123)
    assert youtube._loopback_host({"redirect_uris": ["https://localhost:8443"]}) == ("", 0)
    assert youtube._loopback_host({"redirect_uris": ["https://example.com/cb"]}) == ("", 0)
    assert youtube._loopback_host({"redirect_uris": []}) == ("", 0)


def test_the_listener_answers_on_the_port_the_redirect_uri_names():
    """A URI that does not match the bound socket is the ``redirect_uri_mismatch`` owners blame us for."""
    server, redirect = youtube._open_loopback({"redirect_uris": []})
    try:
        port = int(server.server_address[1])
        assert redirect == f"http://127.0.0.1:{port}"
        assert port > 0
    finally:
        server.server_close()


def test_the_listener_takes_the_registered_port_when_it_is_free():
    first, redirect = youtube._open_loopback({"redirect_uris": ["http://localhost:4599"]})
    try:
        assert redirect == "http://localhost:4599"
    finally:
        first.server_close()


def test_a_busy_registered_port_falls_back_without_lying_about_the_uri(monkeypatch):
    """The URI must describe the socket that is actually listening, or the code lands nowhere.

    This is simulated rather than caused: Windows' ``SO_REUSEADDR`` lets a second listener bind a port a
    first one is holding, so two real sockets here would prove nothing about the fallback path.
    """
    real = youtube.HTTPServer

    def busy_on_the_registered_port(address, handler):
        if int(address[1]) == 4599:
            raise OSError(10048, "Only one usage of each socket address is normally permitted")
        return real(address, handler)

    monkeypatch.setattr(youtube, "HTTPServer", busy_on_the_registered_port)
    server, redirect = youtube._open_loopback({"redirect_uris": ["http://localhost:4599"]})
    try:
        assert redirect.startswith("http://127.0.0.1:") and not redirect.endswith(":4599")
        assert int(redirect.rsplit(":", 1)[1]) == int(server.server_address[1])
    finally:
        server.server_close()


def test_a_client_with_no_loopback_uri_still_gets_a_listener_it_can_answer():
    """A web-app client file has no usable redirect; the flow must not die before the owner sees a URL."""
    server, redirect = youtube._open_loopback({"redirect_uris": ["https://example.com/cb"]})
    try:
        assert redirect.startswith("http://127.0.0.1:")
        assert int(redirect.rsplit(":", 1)[1]) == int(server.server_address[1])
    finally:
        server.server_close()


def test_a_listener_that_cannot_bind_at_all_says_nothing_was_sent(monkeypatch):
    """The refusal is the rare case where even an ephemeral loopback port is unavailable."""
    def refuse(*args, **kwargs):
        raise OSError(10013, "An attempt was made to access a socket in a way forbidden")

    monkeypatch.setattr(youtube, "HTTPServer", refuse)
    with pytest.raises(store.DistributionError) as excinfo:
        youtube._open_loopback({"redirect_uris": ["http://localhost:4599"]})
    assert excinfo.value.kind == "port_busy"
    assert "nothing was sent to Google" in str(excinfo.value)


def test_the_browser_redirect_is_accepted_once_and_only_with_the_right_state():
    server, redirect = youtube._open_loopback({"redirect_uris": []})
    port = int(server.server_address[1])
    youtube._Callback.outcome = {}
    youtube._Callback.expected_state = "expected-state"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        import urllib.error
        import urllib.request

        def hit(query: str) -> int:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/?{query}", timeout=5) as live:
                    return int(live.status)
            except urllib.error.HTTPError as exc:
                return int(exc.code)

        assert hit(f"code={urllib.parse.quote(CODE)}&state=wrong") == 400
        assert youtube._Callback.outcome == {}, "a mismatched state stores nothing"
        assert hit("state=expected-state") == 400, "no code, nothing stored"
        assert hit(f"code={urllib.parse.quote(CODE)}&state=expected-state") == 200
        assert youtube._Callback.outcome == {"code": CODE, "state": "expected-state"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)



class _FakeServer:
    """Enough of an ``HTTPServer`` for :func:`youtube.authorize` to drive.

    Its ``serve_forever`` stands for the browser arriving: when the real listener would have been
    serving the redirect, this one writes the outcome the handler writes. That keeps the consent flow
    testable without a browser, a port, or a wall-clock wait.
    """

    server_address = ("127.0.0.1", 4599)

    def __init__(self, outcome: dict | None = None) -> None:
        self.outcome = {"code": CODE} if outcome is None else dict(outcome)

    def serve_forever(self, poll_interval: float = 0.2) -> None:
        del poll_interval
        youtube._Callback.outcome = {
            **self.outcome,
            "state": youtube._Callback.expected_state,
        }

    def shutdown(self) -> None:
        return None

    def server_close(self) -> None:
        return None


def test_the_code_exchange_is_posted_to_the_uri_the_client_declares(conn, settings, client, env, monkeypatch):
    """Not a URL this build remembers: the client file names its own token endpoint."""
    seen: dict = {}

    def opener(url, method, body, headers, timeout):
        seen["url"] = url
        seen["form"] = (body or b"").decode()
        return 200, {"content-type": "application/json"}, json.dumps(
            {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3599,
             "scope": " ".join(youtube.SCOPES)}
        ).encode()

    monkeypatch.setattr(
        youtube, "_open_loopback", lambda client: (_FakeServer(), "http://localhost:4599")
    )
    result = youtube.authorize(
        settings,
        conn=conn,
        environ=env,
        carrier=carrier(conn, opener, secrets=SECRETS),
        open_browser=None,
        timeout=5.0,
    )
    assert seen["url"] == "https://oauth2.googleapis.com/token"
    assert f"code={urllib.parse.quote(CODE, safe='')}" in seen["form"]
    assert "client_secret" in seen["form"], "the exchange presents the client secret, then forgets it"
    assert result["stored"] is True and result["has_refresh_token"] is True
    assert result["cost_inr"] == 0.0
    assert not any(secret in json.dumps(result) for secret in SECRETS)
    stored = json.loads(credentials.token_file(settings, "youtube").read_text(encoding="utf-8"))
    assert stored["refresh_token"] == REFRESH
    assert "http://localhost:4599" not in json.dumps(result)


def test_a_refused_exchange_stores_no_authorisation(conn, settings, client, env, monkeypatch):
    """Google saying no means nothing on disk, and a message that says so rather than "authorised"."""
    def opener(url, method, body, headers, timeout):
        del url, method, body, headers, timeout
        return (
            400,
            {"content-type": "application/json"},
            json.dumps({"error": "invalid_grant", "error_description": f"code {CODE} bad"}).encode(),
        )

    monkeypatch.setattr(
        youtube, "_open_loopback", lambda client: (_FakeServer(), "http://localhost:4599")
    )
    with pytest.raises(store.DistributionError) as excinfo:
        youtube.authorize(
            settings,
            conn=conn,
            environ=env,
            carrier=carrier(conn, opener, secrets=SECRETS),
            open_browser=None,
            timeout=5.0,
        )
    assert excinfo.value.kind == "token_refused"
    assert "no authorisation was stored" in str(excinfo.value)
    assert CODE not in str(excinfo.value), "the platform echoes the code back; it is still a credential"
    assert credentials.token_file(settings, "youtube").exists() is False


def test_a_redirect_that_never_arrives_says_so(conn, settings, client, env, monkeypatch):
    """Timeout is its own kind, because "you did not finish the browser step" is not a platform failure."""
    monkeypatch.setattr(
        youtube, "_open_loopback", lambda client: (_FakeServer(outcome={}), "http://localhost:4599")
    )
    with pytest.raises(store.DistributionError) as excinfo:
        youtube.authorize(
            settings, conn=conn, environ=env, open_browser=None, timeout=0.0,
            carrier=carrier(conn, lambda *a: pytest.fail("nothing should be sent without a code")),
        )
    assert excinfo.value.kind == "no_code"
    assert "nothing was stored" in str(excinfo.value)


def test_authorize_needs_both_halves_of_the_client(conn, settings, tmp_path, monkeypatch):
    """An id without a secret cannot exchange a code, so asking the owner to open a browser would be cruel."""
    half = tmp_path / "half.json"
    half.write_text(json.dumps({"installed": {"client_id": CLIENT_ID}}), encoding="utf-8")
    with pytest.raises(store.DistributionError) as excinfo:
        youtube.authorize(settings, conn=conn, environ={"LEXBRIEF_YT_CREDENTIALS": str(half)}, timeout=0.1)
    assert excinfo.value.kind == "needs_setup"
    assert "both an id and a secret" in str(excinfo.value)


def test_an_expired_token_is_refreshed_and_the_new_one_persisted(conn, settings, client, env):
    """A refresh that works is stored; one that does not rotate the long token keeps the old value."""
    youtube.store_tokens(
        settings,
        {
            "refresh_token": REFRESH,
            "access_token": ACCESS,
            "expires_at": "2020-01-01T00:00:00+00:00",
            "scopes": list(youtube.SCOPES),
        },
    )
    seen: dict = {}

    def opener(url, method, body, headers, timeout):
        seen["url"] = url
        seen["form"] = (body or b"").decode()
        return 200, {"content-type": "application/json"}, json.dumps(
            {"access_token": "ya29.brand-new-token-value-here", "expires_in": 3599}
        ).encode()

    token = youtube.refresh_access_token(
        settings, conn=conn, environ=env, carrier=carrier(conn, opener, secrets=SECRETS)
    )
    assert token == "ya29.brand-new-token-value-here"
    assert seen["url"] == "https://oauth2.googleapis.com/token"
    assert "grant_type=refresh_token" in seen["form"]
    stored = json.loads(credentials.token_file(settings, "youtube").read_text(encoding="utf-8"))
    assert stored["access_token"] == token
    assert stored["refresh_token"] == REFRESH, "a refresh that did not rotate keeps the old one"


def test_a_current_token_is_used_rather_than_refreshed(conn, settings, env, monkeypatch):
    calls: list[int] = []
    youtube.store_tokens(
        settings,
        {
            "refresh_token": REFRESH,
            "access_token": ACCESS,
            "expires_at": "2099-01-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(youtube, "refresh_access_token", lambda *a, **k: calls.append(1) or "unused")
    assert youtube.current_access_token(settings, conn=conn, environ=env) == ACCESS
    assert calls == []


def test_without_a_consent_the_refresh_names_the_command(client, env, tmp_path, monkeypatch):
    """A machine with a client file but no browser consent is a setup step, not a broken upload."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "other_data"))
    bare = Settings.from_env()
    assert credentials.token_file(bare, "youtube").exists() is False
    with pytest.raises(store.DistributionError) as excinfo:
        youtube.current_access_token(bare, conn=None, environ=env)
    assert excinfo.value.kind == "needs_setup"
    assert "youtube-authorize" in str(excinfo.value)
    assert REFRESH not in str(excinfo.value)


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("", True),
        ("nonsense", True),
        ("2020-01-01T00:00:00+00:00", True),
        ("2099-01-01T00:00:00+00:00", False),
    ],
)
def test_expiry_is_a_utc_question(stamp, expected):
    """A naive local-time read would give a +05:30 machine four hours of life a token never had."""
    assert youtube._expired(stamp) is expected


def test_a_lifetime_is_stored_as_an_absolute_utc_moment():
    """Google gives seconds, not a deadline; a token with no stated end gets no deadline."""
    now = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc).timestamp()
    assert youtube._expiry({"expires_in": 3599}, clock=lambda: now) == "2026-12-12T09:59:59+00:00"
    assert youtube._expiry({"expires_in": 120}, clock=lambda: now) == "2026-12-12T09:02:00+00:00"
    assert youtube._expiry({}, clock=lambda: now) == ""
    assert youtube._expiry({"expires_in": "soon"}, clock=lambda: now) == ""


def test_a_token_that_is_about_to_expire_is_treated_as_expired():
    """The margin exists so a request is never sent with a token that dies in flight."""
    now = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc).timestamp()
    soon = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc) + timedelta(
        seconds=youtube.EXPIRY_MARGIN_SECONDS - 1
    )
    later = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc) + timedelta(
        seconds=youtube.EXPIRY_MARGIN_SECONDS + 60
    )
    assert youtube._expired(soon.isoformat(), clock=lambda: now) is True
    assert youtube._expired(later.isoformat(), clock=lambda: now) is False


# --------------------------------------------------------------------------------- the payload


def test_the_pack_that_covers_the_brief_is_the_one_used(settings, recording, brief, env):
    """``source_brief_ids`` is the link; nothing here guesses from a date or a folder name."""
    pack = youtube.pack_for_brief(settings, "brf_y1", environ=env)
    assert pack["pack_name"] == "week-2026-50"
    assert youtube.pack_for_brief(settings, "brf_unrelated", environ=env) == {}


def test_an_owner_can_name_the_pack_when_two_cover_the_same_story(settings, recording, env):
    assert (
        youtube.pack_for_brief(settings, "", environ={**env, "LEXBRIEF_YT_PACK": "week-2026-50"})
        ["pack_name"]
        == "week-2026-50"
    )
    assert youtube.pack_for_brief(settings, "brf_y1", environ={**env, "LEXBRIEF_YT_PACK": "ghost"}) == {}


def test_the_pack_folder_is_where_the_recording_is_looked_for(settings, recording, env, brief):
    """No ``LEXBRIEF_YT_VIDEO`` is set, so the pack's own directory answers — not a guessed path."""
    assert youtube.video_file(settings, brief_id=brief, environ=env) == recording
    assert youtube.pack_for_brief(settings, brief, environ=env)["directory"] == str(recording.parent)


def test_an_explicit_video_beats_everything_and_a_missing_named_pack_stays_visible(settings, recording, env):
    """A named file wins even when a pack exists; a named pack that is gone is named back in the refusal."""
    elsewhere = recording.parent.parent / "elsewhere.mp4"
    assert youtube.video_file(settings, video=str(elsewhere), brief_id="brf_y1", environ=env) == (
        elsewhere.resolve()
    )
    assert (
        youtube.video_file(settings, environ={**env, youtube.VIDEO_ENV: str(elsewhere)}).name
        == "elsewhere.mp4"
    )
    named = youtube.video_file(settings, brief_id="", environ={**env, youtube.PACK_ENV: "ghost"})
    assert named.parent.name == "ghost", "the refusal points at the folder the owner asked for"
    assert named.name == "video.mp4"


def test_a_title_that_does_not_exist_is_reported_as_missing_rather_than_written(settings, env):
    """§Evidence: an empty headline with no pack behind it produces no title, and says why."""
    piece = _piece(headline="   ")
    meta = youtube.metadata(settings, piece, environ=env)
    assert meta["title"] == ""
    assert any("none was invented" in note for note in meta["_notes"])
    assert meta["_source"] == "headline"


def test_metadata_uses_the_pack_fields(settings, recording, env):
    piece = pieces.from_mapping(
        {
            "brief_id": "brf_y1",
            "event_id": "evt_brf_y1",
            "item_id": "itm_brf_y1",
            "headline": HEADLINE,
            "status": "ok",
            "review_status": "approved",
            "publish_status": "pending",
            "published_at": "",
            "word_count": 588,
            "export_name": "2026-12-12-ai-liability-brf_y1.md",
        }
    )
    meta = youtube.metadata(settings, piece, environ=env)
    assert meta["title"] == HEADLINE, "the pack's first title option"
    assert meta["_source"] == "pack"
    assert meta["privacyStatus"] == "private", "the default is the least visible setting"
    assert meta["categoryId"] == youtube.NEWS_CATEGORY_ID
    assert meta["tags"] == ["supremecourt", "ailiability"]
    assert "AI liability hearing" in meta["description"]
    assert SITE in meta["description"], "the published page is linked, not invented"
    assert "covers 2 stories" in meta["description"]
    assert meta["_pack"] == "week-2026-50"
    assert meta["_notes"] == []


def test_an_override_title_is_marked_as_one_and_a_long_one_is_reported_as_cut(settings, recording, env):
    piece = _piece()
    long = "N" * 140
    meta = youtube.metadata(settings, piece, environ={**env, "LEXBRIEF_YT_TITLE": long})
    assert meta["_source"] == "override"
    assert len(meta["title"]) == youtube.TITLE_LIMIT
    assert any("title cut from 140" in note for note in meta["_notes"])


def test_a_headline_is_the_fallback_and_is_never_invented(settings, env):
    """No pack at all: the description is the headline plus the site link, and nothing more."""
    piece = _piece(headline="A story with no pack behind it")
    meta = youtube.metadata(settings, piece, environ=env)
    assert meta["title"] == "A story with no pack behind it"
    assert meta["_source"] == "headline"
    assert meta["description"].startswith("A story with no pack behind it")
    assert meta["tags"] == []


def test_visibility_widens_only_when_the_owner_asked_for_it(settings, env):
    piece = _piece()
    assert youtube.metadata(settings, piece, environ=env)["privacyStatus"] == "private"
    assert youtube.metadata(settings, piece, environ={**env, "LEXBRIEF_YT_PRIVACY": "unlisted"})["privacyStatus"] == "unlisted"
    wrong = youtube.metadata(settings, piece, environ={**env, "LEXBRIEF_YT_PRIVACY": "everyone"})
    assert wrong["privacyStatus"] == "private"
    assert any("everyone" in note for note in wrong["_notes"])


def test_an_invalid_category_is_refused_with_a_note_rather_than_sent(settings, env):
    piece = _piece()
    meta = youtube.metadata(settings, piece, environ={**env, "LEXBRIEF_YT_CATEGORY": "News"})
    assert meta["categoryId"] == youtube.NEWS_CATEGORY_ID
    assert any("not a numeric category id" in note for note in meta["_notes"])
    assert youtube.metadata(settings, piece, environ={**env, "LEXBRIEF_YT_CATEGORY": "27"})["categoryId"] == "27"


def test_the_body_google_gets_has_no_bookkeeping_keys(settings, env):
    body = youtube._snippet_body(youtube.metadata(settings, _piece(), environ=env))
    assert set(body) == {"snippet", "status"}
    assert set(body["snippet"]) == {"title", "description", "tags", "categoryId"}
    assert body["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    assert "publishAt" not in body["status"], "no schedule was asked for, so none is claimed"
    assert _keys(body) == {"snippet", "status", "title", "description", "tags", "categoryId",
                           "privacyStatus", "selfDeclaredMadeForKids"}
    assert not [key for key in _keys(body) if key.startswith("_")], "our notes stay on our side"


def _keys(node, found=None):
    """Every mapping key anywhere inside a JSON-shaped value — the honest version of "not in the dump"."""
    found = set() if found is None else found
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(str(key))
            _keys(value, found)
    elif isinstance(node, list):
        for value in node:
            _keys(value, found)
    return found


def test_a_schedule_the_owner_did_set_is_passed_through(settings, env):
    body = youtube._snippet_body(
        {**youtube.metadata(settings, _piece(), environ=env), "publishAt": "2026-12-20T09:00:00Z"}
    )
    assert body["status"]["publishAt"] == "2026-12-20T09:00:00Z"


def _piece(**kwargs):
    data = {
        "brief_id": "brf_y1",
        "event_id": "evt_brf_y1",
        "item_id": "itm_brf_y1",
        "headline": HEADLINE,
        "status": "ok",
        "review_status": "approved",
        "publish_status": "pending",
        "published_at": "",
        "word_count": 588,
        "export_name": "2026-12-12-ai-liability-brf_y1.md",
    }
    data.update(kwargs)
    return pieces.from_mapping(data)


def test_no_public_origin_means_no_link_rather_than_a_guessed_one(settings, env):
    piece = _piece()
    assert youtube.piece_source_urls(settings, piece, environ={"LEXBRIEF_YT_CREDENTIALS": env["LEXBRIEF_YT_CREDENTIALS"]}) == []


# -------------------------------------------------------------------------------------------------


def test_plan_reports_readiness_without_touching_anything(conn, settings, client, env, monkeypatch):
    """A plan is a question, not a side effect: no row, no call, no token read."""
    monkeypatch.setattr(http, "_urlopen", lambda *a, **k: pytest.fail("plan opened a socket"))
    plan = youtube.plan(settings, brief_id="brf_y1", environ=env)
    assert plan["ready"] is False, "a client file alone is not an authorisation"
    assert plan["video"]["exists"] is False
    assert plan["metadata"]["available"] is False
    assert plan["cost_inr"] == 0.0
    assert store.for_brief(conn, "brf_y1") == []
    assert conn.execute("SELECT COUNT(*) AS n FROM provider_calls").fetchone()["n"] == 0


def test_plan_previews_the_words_once_the_brief_is_readable(conn, settings, client, env, recording, brief, authorized):
    plan = youtube.plan(settings, brief_id=brief, environ=env, conn=conn)
    assert plan["ready"] is True
    assert plan["video"] == {
        "path": str(recording),
        "exists": True,
        "bytes": SMALL + 1024,
        "content_type": "video/mp4",
        "chunk_bytes": youtube.CHUNK_BYTES,
        "chunks": 1,
    }, "257 KiB inside the default 4 MiB chunk is one request, not two"
    preview = plan["metadata"]
    assert preview["available"] is True
    assert preview["title"] == HEADLINE
    assert preview["privacy"] == "private"
    assert preview["pack"] == "week-2026-50"


def test_plan_says_why_a_brief_cannot_be_previewed(conn, settings, client, env, authorized):
    plan = youtube.plan(settings, brief_id="brf_missing", environ=env, conn=conn)
    assert plan["metadata"]["available"] is False
    assert "brf_missing" in plan["metadata"]["why"]


def test_a_paused_owner_stops_this_before_any_socket(conn, settings, client, env, recording, brief, authorized, google):
    controls.pause(conn, actor="owner", reason="weekend")
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "held"
    assert google.seen == [], "a pause means the platform was never contacted"
    assert store.get(conn, "youtube", brief)["state"] == "held"
    assert "resume" in result.detail


def test_an_unconfigured_channel_defers_with_the_owner_next_step(conn, settings, recording, brief, google):
    result = push(conn, settings, env={}, google=google, brief_id=brief)
    assert result.state == "deferred"
    assert "LEXBRIEF_YT_CREDENTIALS" in result.detail
    assert google.seen == []


def test_a_consent_that_was_never_given_defers_rather_than_failing(conn, settings, client, env, recording, brief, google):
    """The distinction matters: one is a setup step, the other is a broken upload."""
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "deferred"
    assert "youtube_oauth.json" in result.detail or "youtube-authorize" in result.detail
    assert google.seen == []


def test_an_approved_but_unshippable_brief_cannot_reach_google(conn, settings, client, env, recording, authorized, google):
    add_brief(conn, "brf_draft", review="draft")
    with pytest.raises(store.DistributionError) as excinfo:
        push(conn, settings, env=env, google=google, brief_id="brf_draft")
    assert excinfo.value.kind in ("not_shipable", "not_approved", "not_shippable")
    assert google.seen == []


def test_no_recording_defers_and_names_the_path_it_looked_at(conn, settings, client, env, brief, authorized, google):
    result = push(conn, settings, env=env, google=google, brief_id=brief, video=str(Path("Z:/nowhere.mp4")))
    assert result.state == "deferred"
    assert "nowhere.mp4" in result.detail
    assert result.file.endswith("nowhere.mp4")
    assert google.seen == []


def test_an_empty_file_is_not_an_upload(conn, settings, client, env, recording, brief, authorized, google):
    recording.write_bytes(b"")
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "deferred"
    assert "empty" in result.detail
    assert google.seen == []


@pytest.mark.parametrize(
    ("name", "accepted"),
    [
        ("clip.mp4", True),
        ("clip.mov", True),
        ("clip.webm", True),
        ("clip.mkv", True),
        ("script.txt", False),
        ("notes.md", False),
        ("clip", False),
    ],
)
def test_only_a_file_the_platform_will_call_a_video_is_offered(
    conn, settings, client, env, recording, brief, authorized, google, name, accepted
):
    """The MIME type comes from the extension, and a wrong one is caught here rather than by Google."""
    other = recording.parent / name
    other.write_bytes(b"content of some kind")
    result = push(conn, settings, env=env, google=google, brief_id=brief, video=str(other))
    if accepted:
        assert result.state == "published", result.detail
    else:
        assert result.state == "deferred"
        assert "video MIME type" in result.detail
        assert result.error == "the file type is not a recognised video"
        assert google.seen == []


def test_automatic_publishing_still_needs_its_opt_in(conn, settings, client, env, recording, brief, authorized, google):
    result = push(conn, settings, env=env, google=google, brief_id=brief, automatic=True)
    assert result.state == "deferred"
    assert "distribute.cmd auto --platform youtube" in result.detail
    assert google.seen == []


# ------------------------------------------------------------------------------------- sending


def test_the_happy_path_uploads_in_ranges_and_reads_the_answer_back(
    conn, settings, client, env, recording, brief, authorized, google
):
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "published" and result.ok and result.verified
    assert result.video_id == VIDEO_ID
    assert result.url == f"https://www.youtube.com/watch?v={VIDEO_ID}"
    assert result.privacy == "private"
    assert result.size_bytes == SMALL + 1024
    assert result.chunks == 2, "a 256 KiB file over a 256 KiB chunk size, plus the remainder"
    assert google.ranges() == [
        f"bytes 0-{SMALL - 1}/{SMALL + 1024}",
        f"bytes {SMALL}-{SMALL + 1023}/{SMALL + 1024}",
    ], "contiguous ranges to the exact size, no gaps and no overlap"
    assert all(entry["auth"].startswith("Bearer ") for entry in google.seen)
    assert google.methods() == ["POST", "PUT", "PUT", "GET"]


def test_a_verified_row_is_the_only_one_that_claims_the_video_is_live(
    conn, settings, client, env, recording, brief, authorized, google
):
    push(conn, settings, env=env, google=google, brief_id=brief)
    row = store.get(conn, "youtube", brief)
    assert row["state"] == "published" and row["verified_flag"] is True
    assert row["external_id"] == VIDEO_ID
    assert row["published_at"]
    assert json.loads(row["detail_json"])["privacy"] == "private"


def test_the_upload_start_carries_the_metadata_and_the_declared_size(
    conn, settings, client, env, recording, brief, authorized, google
):
    """The start body is the snippet and nothing else; the bytes are only announced, never sent yet."""
    push(conn, settings, env=env, google=google, brief_id=brief)
    start = google.seen[0]
    assert start["method"] == "POST" and "uploadType=resumable" in start["url"]
    assert "part=snippet%2Cstatus" in start["url"] or "part=snippet,status" in start["url"]
    assert set(start["json"]) == {"snippet", "status"}, "no bookkeeping keys reach the platform"
    assert start["json"]["snippet"]["title"] == HEADLINE
    assert start["headers"]["x-upload-content-type"] == "video/mp4"
    assert start["headers"]["x-upload-content-length"] == str(SMALL + 1024)
    assert start["bytes"] < 4096, "the start body is metadata-sized, never video-sized"
    chunk = google.seen[1]
    assert chunk["json"] is None and chunk["bytes"] == SMALL, "the first bytes arrive on the first PUT"


def test_the_session_url_is_the_one_google_returned(
    conn, settings, client, env, recording, brief, authorized, google
):
    """The program does not compose an upload URL from a template; it uses the ``Location`` it was given."""
    push(conn, settings, env=env, google=google, brief_id=brief)
    puts = [entry["url"] for entry in google.seen if entry["method"] == "PUT"]
    assert len(puts) == 2, "the fixture is one chunk plus a remainder"
    assert set(puts) == {SESSION}
    assert "uploadType=resumable" not in puts[0], "the bytes go to the session URI, not the start URL"


def test_a_401_from_the_platform_is_a_failure_in_its_own_words(
    conn, settings, client, env, recording, brief, authorized, google
):
    """A token Google will not take is a failed attempt, described by what Google said — minus the token."""
    google.start = (
        401,
        {"content-type": "application/json"},
        json.dumps({"error": {"message": f"Invalid Credentials, token {ACCESS}"}}).encode(),
    )
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "Invalid Credentials" in result.detail
    assert ACCESS not in result.detail
    assert ACCESS not in json.dumps(store.get(conn, "youtube", brief))
    assert result.video_id == "" and result.url == ""


def test_a_refused_token_refresh_defers_before_any_byte(
    conn, settings, client, env, recording, brief, authorized, google
):
    """No consent is a setup problem the owner can fix, not a platform failure to retry."""
    def no_token():
        raise store.DistributionError(
            f"no stored authorisation: run scripts\\distribute.cmd youtube-authorize ({REFRESH})",
            kind="needs_setup",
        )

    result = push(conn, settings, env=env, google=google, brief_id=brief, token_provider=no_token)
    assert result.state == "deferred"
    assert "youtube-authorize" in result.detail
    assert REFRESH not in result.detail, "even our own message must not carry the secret"
    assert google.seen == [], "the platform was never contacted"


def test_a_deferred_push_costs_no_attempt_because_it_reached_for_nothing(
    conn, settings, client, env, recording, brief, authorized, google
):
    push(conn, settings, env=env, google=google, brief_id=brief, video="Z:/gone.mp4")
    assert store.get(conn, "youtube", brief)["attempts"] == 0


def test_an_interrupted_upload_keeps_its_attempt_even_after_a_deferred_one(
    conn, settings, client, env, recording, brief, authorized, google
):
    """The counter is about the push that reached for the platform, whichever way it ended."""
    google.start = (403, {"content-type": "application/json"}, b'{"error": {"message": "no"}}')
    push(conn, settings, env=env, google=google, brief_id=brief)
    assert store.get(conn, "youtube", brief)["attempts"] == 1


def test_a_refused_start_records_the_reason_and_no_video(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.start = (403, {"content-type": "application/json"}, json.dumps(
        {"error": {"message": "The caller does not have permission"}}).encode())
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "does not have permission" in result.detail
    assert result.video_id == "" and result.url == ""
    assert store.get(conn, "youtube", brief)["state"] == "failed"


def test_no_location_header_means_no_upload_was_claimed(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.start = (200, {"x-youtube-quota-remaining": "9900"}, b"{}")
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "no upload URL" in result.detail


def test_a_chunk_failure_reports_the_bytes_the_platform_holds(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.fail_chunk = 1
    google.fail_with = (
        500,
        {"range": f"bytes=0-{SMALL - 1}"},
        json.dumps({"error": f"server blew up, token {ACCESS}"}).encode(),
    )
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "holds 262144 of" in result.detail
    assert ACCESS not in result.detail and ACCESS not in json.dumps(store.get(conn, "youtube", brief))


def test_a_response_that_never_finishes_is_not_reported_as_success(
    conn, settings, client, env, recording, brief, authorized, google
):
    """308 forever: every byte went, the platform never accepted the upload as complete."""
    google.interim = (308, {"range": "bytes=0-999"}, b"")
    google.final = (308, {"range": "bytes=0-999"}, b"")
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "308" in result.detail
    assert result.video_id == ""


def test_a_201_early_is_an_incomplete_upload(
    conn, settings, client, env, recording, brief, authorized, google
):
    """If the platform closes the session after the first chunk, it does not hold the whole video."""
    google.interim = google.final
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "incomplete" in result.detail


def test_bytes_without_an_id_are_not_a_publish(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.no_id_on_final = True
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "failed"
    assert "no video id" in result.detail
    assert result.url == ""


@pytest.mark.parametrize(
    ("payload", "expect_verified"),
    [
        ({"uploadStatus": "processing", "privacyStatus": "private"}, False),
        ({"uploadStatus": "processed", "privacyStatus": "public"}, False),
        ({"uploadStatus": "processed", "privacyStatus": "private"}, True),
        ({}, False),
    ],
)
def test_the_read_back_decides_what_the_row_claims(
    conn, settings, client, env, recording, brief, authorized, google, payload, expect_verified
):
    google.read_back = (
        200,
        {"content-type": "application/json"},
        json.dumps({"items": [{"id": VIDEO_ID, "snippet": {"title": HEADLINE}, "status": payload}]}).encode(),
    )
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.verified is expect_verified
    assert store.get(conn, "youtube", brief)["verified_flag"] is expect_verified


def test_a_title_the_api_does_not_agree_to_is_not_verified(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.read_back = (
        200,
        {"content-type": "application/json"},
        json.dumps(
            {
                "items": [
                    {
                        "id": VIDEO_ID,
                        "snippet": {"title": "Some other channel's video"},
                        "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                    }
                ]
            }
        ).encode(),
    )
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.state == "published" and result.verified is False
    assert "rather than what this build sent" in result.detail


def test_an_empty_read_back_says_the_record_was_not_found(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.read_back = (200, {"content-type": "application/json"}, b'{"items": []}')
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.verified is False
    assert "no record for that id" in result.detail


def test_an_unauthenticated_read_back_admits_it_was_not_asked(
    conn, settings, client, env, recording, brief, authorized, google
):
    """Silently reporting "nothing there" would be a wrong fact; the token was simply not supplied."""
    check = youtube.verify_upload(conn, VIDEO_ID, carrier=None, environ=env)
    assert check["checked"] is False
    assert "never attempted" in check["detail"]


def test_the_watch_page_is_never_the_proof(conn, settings, client, env, recording, brief, authorized, google):
    """``www.youtube.com`` is not on the publish allow-list, and an HTML page is weaker evidence anyway."""
    push(conn, settings, env=env, google=google, brief_id=brief)
    hosts = {urllib.parse.urlsplit(entry["url"]).netloc for entry in google.seen}
    assert hosts == {"www.googleapis.com"}
    urls = [row["url"] for row in store.for_brief(conn, brief)]
    assert all("youtube.com" in url for url in urls if url), "the URL is for reading, never for fetching"


# ------------------------------------------------------------------------------------ the ledger


def test_one_push_counts_as_one_attempt_whatever_it_ends_as(
    conn, settings, client, env, recording, brief, authorized, google
):
    push(conn, settings, env=env, google=google, brief_id=brief)
    assert store.get(conn, "youtube", brief)["attempts"] == 1
    google.fail_chunk = 0
    push(conn, settings, env=env, google=google, brief_id=brief)
    assert store.get(conn, "youtube", brief)["attempts"] == 2, "the earlier success is not re-counted"


def test_a_deferred_push_costs_an_attempt_because_it_reached_for_nothing(
    conn, settings, client, env, recording, brief, authorized, google
):
    push(conn, settings, env=env, google=google, brief_id=brief, video="Z:/gone.mp4")
    assert store.get(conn, "youtube", brief)["attempts"] == 0


def test_the_byte_phase_is_one_ledger_row_not_one_per_chunk(
    conn, settings, client, env, recording, brief, authorized, google
):
    """The upload is one event. Seventy-five rows would hide the two calls that matter."""
    recording.write_bytes(b"A" * (SMALL * 3 + 10))
    push(conn, settings, env=env, google=google, brief_id=brief)
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT status, detail FROM provider_calls WHERE provider_id = ? ORDER BY call_id",
            (youtube.PROVIDER_ID,),
        )
    ]
    bytes_rows = [r for r in rows if "resumable bytes" in r["detail"]]
    assert len(bytes_rows) == 1
    assert "4 chunk(s)" in bytes_rows[0]["detail"]
    assert "308" in bytes_rows[0]["detail"], "the intermediate answers are kept, inside the one row"
    assert [r["status"] for r in rows] == ["ok", "ok", "ok"], (
        "start, bytes, read-back — and no row per chunk"
    )


def test_every_row_this_path_writes_is_free(conn, settings, client, env, recording, brief, authorized, google):
    push(conn, settings, env=env, google=google, brief_id=brief)
    costs = [row["cost_inr"] for row in conn.execute("SELECT cost_inr FROM provider_calls")]
    assert costs and set(costs) == {0, 0.0}


def test_quota_on_the_row_is_the_provider_s_own_header(
    conn, settings, client, env, recording, brief, authorized, google
):
    """§7: a displayed number came from the platform. Nothing here converts an estimate into one."""
    push(conn, settings, env=env, google=google, brief_id=brief)
    provider = conn.execute(
        "SELECT quota_reported FROM providers WHERE provider_id = ?", (youtube.PROVIDER_ID,)
    ).fetchone()
    assert "x-youtube-quota-remaining: 9899" in provider["quota_reported"]
    assert "10000" not in provider["quota_reported"], "the daily allowance is documentation, not a reading"


def test_a_provider_that_says_nothing_about_quota_says_so(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.start = (200, {"location": SESSION}, b"{}")
    google.interim = (308, {}, b"")
    google.final = (201, {"content-type": "application/json"}, json.dumps({"id": VIDEO_ID}).encode())
    google.read_back = (200, {"content-type": "application/json"}, json.dumps(
        {"items": [{"id": VIDEO_ID, "snippet": {"title": HEADLINE},
                    "status": {"uploadStatus": "processed", "privacyStatus": "private"}}]}).encode())
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    assert result.verified is True
    assert result.quota_reported == NOT_EXPOSED


def test_no_credential_appears_in_anything_this_module_returns_or_writes(
    conn, settings, client, env, recording, brief, authorized, google
):
    google.fail_chunk = 0
    google.fail_with = (500, {}, json.dumps({"error": f"revoked {REFRESH} for {CLIENT_SECRET}"}).encode())
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    blob = json.dumps(result.as_dict()) + json.dumps(store.get(conn, "youtube", brief) or {})
    blob += json.dumps(
        [dict(r) for r in conn.execute("SELECT * FROM provider_calls")]
        + [dict(r) for r in store.for_brief(conn, brief)]
        + youtube.render_markdown(result)
        + youtube.render_markdown(store.get(conn, "youtube", brief) or {})
    )
    leaks = [secret for secret in SECRETS if secret in blob]
    assert leaks == []
    assert "<redacted>" in blob, "the message is kept, the value is not"


def test_the_refresh_token_never_leaves_the_machine_it_was_written_on(
    conn, settings, client, env, recording, brief, authorized
):
    """Readiness reports the authorisation as a *filename*; the value stays in the gitignored store."""
    readiness = credentials.check("youtube", settings=settings, environ=env)
    blob = json.dumps(readiness.as_dict()) + json.dumps(credentials.describe(readiness))
    assert readiness.ready is True
    assert REFRESH not in blob and ACCESS not in blob and CLIENT_SECRET not in blob
    assert "youtube_oauth.json" in blob, "the finding names the file, which is what an owner needs"
    stored = authorized.read_text(encoding="utf-8")
    assert REFRESH in stored
    assert authorized == settings.admin_root / "youtube_oauth.json", "the gitignored directory, nowhere else"


# ------------------------------------------------------------------ reporting and the next step


def test_markdown_reads_both_a_result_and_a_stored_row(conn, settings, client, env, recording, brief, authorized, google):
    result = push(conn, settings, env=env, google=google, brief_id=brief)
    live = "\n".join(youtube.render_markdown(result))
    stored = "\n".join(youtube.render_markdown(store.get(conn, "youtube", brief)))
    assert "verified" in live
    for text in (live, stored):
        assert "youtube" in text
        assert "- cost: 0.00 INR" in text
        assert VIDEO_ID in text
    assert "chunk(s)" in live
    assert "visibility: private" in stored


def test_markdown_of_a_deferred_row_says_what_to_do(conn, settings, recording, brief, google):
    push(conn, settings, env={}, google=google, brief_id=brief)
    text = "\n".join(youtube.render_markdown(store.get(conn, "youtube", brief)))
    assert "not verified" not in text
    assert "LEXBRIEF_YT_CREDENTIALS" in text


def test_the_setup_steps_are_commands_not_advice(conn, settings, client, env, recording):
    """A step an owner can paste beats a paragraph about OAuth. The same strings the panel prints."""
    plan = youtube.plan(settings, brief_id="brf_y1", environ=env)
    steps = youtube.setup_steps(plan)
    assert plan["ready"] is False, "a client file alone is not a consent"
    assert any("scripts\\distribute.cmd youtube-authorize" in step for step in steps)
    assert any("youtube_oauth.json" in step for step in steps)
    assert any("gitignored" in step for step in steps), "the owner is told where the secret lands"


def test_a_machine_with_no_client_at_all_is_told_which_app_to_create(conn, settings, tmp_path, monkeypatch):
    """The 'Desktop app' wording matters: a Web app client cannot receive a loopback redirect."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "bare"))
    bare = Settings.from_env()
    plan = youtube.plan(bare, brief_id="brf_y1", environ={})
    steps = youtube.setup_steps(plan)
    assert any("Desktop app" in step for step in steps)
    assert any(credentials.YT_CREDENTIALS_ENV in step for step in steps)
    assert plan["cost_inr"] == 0.0
    assert "quota_reported" not in json.dumps(plan), "a plan reports setup, never a number it has not read"


def test_setup_steps_point_at_the_recording_when_only_that_is_missing(conn, settings, client, env, brief, authorized):
    plan = youtube.plan(settings, brief_id=brief, environ=env)
    steps = youtube.setup_steps(plan)
    assert any("LEXBRIEF_YT_VIDEO" in step for step in steps)


def test_a_completed_upload_needs_no_setup_steps(conn, settings, client, env, recording, brief, authorized, google):
    push(conn, settings, env=env, google=google, brief_id=brief)
    plan = youtube.plan(settings, brief_id=brief, environ=env)
    assert plan["ready"] is True
    assert youtube.setup_steps(plan) == []
