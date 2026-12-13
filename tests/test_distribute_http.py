"""The promises :mod:`lexbrief.distribute.http` makes — the one way a publish reaches the internet.

Ten things are tested here, because every one of them is a rule that would be silently lost if the
check lived in the adapters instead of here:

1. **Policy runs before the socket**, and again on every redirect. An off-list host never has the
   injected opener called at all, and a ``Location:`` pointing at one is refused rather than followed.
2. **A refusal is a result, not an exception.** ``policy_refused`` comes back as a :class:`Response`
   with ``guarded = False``, so an adapter can tell "the host is not allowed" from "the host said no".
3. **Every attempt is ledgered — the refused and the failed ones included** — with ``cost_inr = 0``,
   through :meth:`ProviderRegistry.record_call`. A log of successes only is marketing.
4. **A non-2xx answer keeps the platform's own words** and the status, because 403-insufficient-
   permissions and cannot-reach-the-host are different facts an owner acts on differently.
5. **A quota number is only ever the provider's own.** ``quota_reported`` is read from response
   headers, and where there are none it stays ``not exposed by provider``.
6. **A manual route cannot become a call.** :data:`ProviderSpec.manual_only` records ``refused``
   instead of ``error``, which keeps a declared-manual channel from looking like a broken one.
7. **Credentials do not survive into the record** — not in a ``name=value`` pair, not in a pasted
   header, and not as a bare literal a CLI printed in prose. That last one is what
   ``Transport(secrets=…)`` is for, and it is tested with a value that matches no pattern.
8. **The redirect loop is bounded** by :data:`MAX_REDIRECTS` rather than running until a server
   tires of it.
9. **The capability is the declared one.** A publish adapter asking for the analytics allow-list is
   the exact hole the capability split exists to close, so it raises at construction.
10. **The multipart encoder is correct enough to test by parsing back**, since the standard library
    has no encoder and a malformed body would only show up on a real platform.

No test in this file opens a socket: :class:`Transport` takes an ``opener`` seam, and the recorded
rows go to an in-memory database. The credentials below are invented for the assertion.
"""

from __future__ import annotations

import json
import pytest

from lexbrief.distribute import http
from lexbrief.providers.catalogue import NOT_EXPOSED

NOW = "2026-12-12T09:00:00+00:00"
ITEM = "itm_http0001"
PAGES_URL = "https://mohiths-brief.pages.dev/brief/x.md"
GRAPH_URL = "https://graph.facebook.com/v23.0/178414/me/media"
SECRET = "cft_9931zz"
REFRESH = "1//0abcdefGHIJKrefresh-token-value"


@pytest.fixture()
def conn():
    """An empty v5 database with the catalogue synced, the way the app leaves it at startup.

    The sync matters: a call's quota answer is written onto the provider's own row, so without it
    the UPDATE would match nothing and the honest-header tests would prove nothing.
    """
    from lexbrief.providers.registry import ProviderRegistry
    from lexbrief.storage.repo import connect

    connection = connect(":memory:")
    ProviderRegistry(connection).sync()
    yield connection
    connection.close()


def calls(conn):
    """The ledger this test just wrote, newest first by rowid."""
    return [dict(row) for row in conn.execute("SELECT * FROM provider_calls ORDER BY rowid")]


def transport(conn=None, *, provider_id="website-deploy", capability="publish", opener=None,
             **kwargs):
    return http.Transport(
        provider_id=provider_id,
        capability=capability,
        conn=conn,
        item_id=ITEM,
        opener=opener or (lambda *args: (200, {"content-type": "application/json"}, b'{}')),
        **kwargs,
    )


# --------------------------------------------------------------------------- construction


def test_an_adapter_cannot_borrow_another_capability(conn):
    """Construction refuses a mismatched pair, so the split cannot be crossed by a typo."""
    with pytest.raises(http.TransportError) as caught:
        transport(conn, provider_id="website-deploy", capability="analytics")
    assert "analytics" in str(caught.value)
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 0


def test_an_undeclared_provider_cannot_be_used():
    """No catalogue row, no transport — the ids are not free-form strings."""
    with pytest.raises(http.TransportError):
        http.Transport(provider_id="tiktok-api", capability="publish")


# --------------------------------------------------------------------------- the guard


def test_an_off_list_host_is_never_touched(conn):
    """The opener is not called, and the row says so with a reason an owner can act on."""
    seen = []

    def spy(url, method, body, headers, timeout):
        seen.append(url)
        return 200, {}, b"should never happen"

    response = transport(conn, opener=spy).request("GET", "https://api.openai.com/v1/images")
    assert seen == [], "policy runs before the socket, not after it"
    assert response.error == "policy_refused"
    assert response.guarded is False
    assert response.ok is False
    assert "metered" in response.detail or "not on the allow-list" in response.detail
    assert calls(conn)[0]["status"] == "refused"
    assert calls(conn)[0]["cost_inr"] == 0


def test_a_redirect_to_an_off_list_host_is_refused_not_followed(conn):
    """The hop is re-guarded, so a platform cannot hand this build a metered URL to fetch."""
    hits = []

    def opener(url, method, body, headers, timeout):
        hits.append(url)
        if len(hits) == 1:
            return 302, {"location": "https://api.stripe.com/v1/charges"}, b""
        return 200, {}, b"payload"

    response = transport(conn, provider_id="youtube-upload", capability="publish",
                         opener=opener).request("GET", "https://www.googleapis.com/x")
    assert len(hits) == 1, "the second hop was reached, which is the whole point of re-guarding"
    assert response.error == "policy_refused"
    assert "stripe.com" in response.url


def test_a_redirect_within_the_allow_list_is_followed(conn):
    """The same mechanism must not break the legitimate single hop a platform really does."""
    def opener(url, method, body, headers, timeout):
        if url.endswith("/old"):
            return 301, {"location": "/new"}, b""
        return 200, {"content-type": "text/markdown"}, b"# live"

    response = transport(conn, opener=opener).request("GET", f"{PAGES_URL.rsplit('/', 1)[0]}/old")
    assert response.ok is True
    assert response.url.endswith("/new")
    assert response.text() == "# live"
    assert [row["status"] for row in calls(conn)] == ["ok"]


def test_the_redirect_loop_is_bounded(conn):
    """A server that keeps redirecting gets the last answer it sent, not a hang."""
    def opener(url, method, body, headers, timeout):
        return 302, {"location": f"https://mohiths-brief.pages.dev/hop/{url.rsplit('/', 1)[-1]}"}, b""

    response = transport(conn, opener=opener).request("GET", "https://mohiths-brief.pages.dev/hop/1")
    assert response.status == 302
    assert response.attempts == http.MAX_REDIRECTS + 1


def test_an_https_requirement_and_a_non_http_scheme_are_refused(conn):
    """``file:`` is not a request this build will make, however it arrived in a config."""
    response = transport(conn).request("GET", "file:///c:/windows/win.ini")
    assert response.error == "policy_refused"
    assert "only http(s)" in response.detail


# --------------------------------------------------------------------------- outcomes


def test_a_rejection_keeps_the_platforms_own_words(conn):
    """403 with a message is the fact; ``insufficient permissions`` is what an owner can fix."""
    def opener(url, method, body, headers, timeout):
        return 403, {"content-type": "application/json"}, json.dumps(
            {"error": {"message": "insufficient permissions", "code": 10, "type": "OAuthException"}}
        ).encode()

    response = transport(conn, opener=opener).request("POST", PAGES_URL)
    assert response.ok is False
    assert response.error == "http_403"
    assert response.status == 403
    assert "insufficient permissions" in response.detail
    row = calls(conn)[0]
    assert row["status"] == "error"
    assert row["cost_inr"] == 0
    assert row["item_id"] == ITEM
    assert row["capability"] == "publish"


def test_a_dead_host_is_an_outcome_with_a_name(conn):
    """The exception type is the finding; a crash in a publish path would lose the row."""
    def opener(url, method, body, headers, timeout):
        raise ConnectionRefusedError("connection refused by 127.0.0.1")

    response = transport(conn, opener=opener).request("GET", PAGES_URL)
    assert response.error == "ConnectionRefusedError"
    assert "connection refused" in response.detail
    assert response.status == 0
    assert calls(conn)[0]["status"] == "error"


def test_a_rate_limit_is_recorded_as_such_with_the_providers_number(conn):
    """429 separates from 500 because the owner's action differs — wait, or fix the code.

    The number lands on the provider's row rather than on the call, because the call ledger is an
    append-only record of attempts and "what is this route's allowance right now" is one answer.
    """
    def opener(url, method, body, headers, timeout):
        return 429, {"content-type": "text/plain", "Retry-After": "3600",
                     "X-RateLimit-Remaining": "0"}, b"slow down"

    response = transport(conn, opener=opener).request("GET", PAGES_URL)
    assert response.status == 429
    assert calls(conn)[0]["status"] == "rate_limited"
    reported = conn.execute(
        "SELECT state, quota_reported FROM providers WHERE provider_id = 'website-deploy'"
    ).fetchone()
    assert "Retry-After: 3600" in reported["quota_reported"]
    assert "X-RateLimit-Remaining: 0" in reported["quota_reported"]
    assert reported["state"] != "ready", "a rate-limited route must not keep looking usable"


def test_a_silence_about_quota_is_reported_as_silence(conn):
    """§7: a displayed number came from the provider, or nothing is displayed at all."""
    def opener(url, method, body, headers, timeout):
        return 500, {"content-type": "text/plain"}, b"backend exploded"

    transport(conn, opener=opener).request("GET", PAGES_URL)
    assert calls(conn)[0]["status"] == "error"
    reported = conn.execute(
        "SELECT quota_reported FROM providers WHERE provider_id = 'website-deploy'"
    ).fetchone()["quota_reported"]
    assert reported == NOT_EXPOSED


def test_a_declared_manual_route_records_a_refusal_not_a_failure(conn):
    """Instagram's row is manual today; a 400 there must not read as a broken integration."""
    def opener(url, method, body, headers, timeout):
        return 400, {"content-type": "application/json"}, json.dumps(
            {"error": {"message": "Unsupported request: POST"}}
        ).encode()

    response = transport(conn, provider_id="instagram-graph", opener=opener).request(
        "POST", GRAPH_URL
    )
    assert response.ok is False
    statuses = [row["status"] for row in calls(conn)]
    assert statuses == ["refused"]


def test_an_authorized_success_needs_no_ledger_row_to_be_believed(conn):
    """Without a connection the transport still works — and records nothing anywhere."""
    carrier = transport(opener=lambda *args: (200, {}, b'{"success": true}'))
    response = carrier.request("POST", PAGES_URL, body=b"{}", content_type="application/json")
    assert response.ok is True
    assert carrier.ledger()[0]["detail"] == "accepted"
    assert carrier.summary()["requests"] == 1


# --------------------------------------------------------------------------- the record


def test_the_summary_counts_every_try_without_inventing_anything(conn):
    """Requests, kinds, seconds and hosts — the four numbers a status page shows."""
    def opener(url, method, body, headers, timeout):
        if url.endswith("/bad"):
            return 500, {}, b""
        return 200, {}, b""

    carrier = transport(conn, opener=opener)
    carrier.request("GET", PAGES_URL)
    carrier.request("GET", f"{PAGES_URL}/bad")
    carrier.request("GET", "https://api.openai.com/nope")
    summary = carrier.summary()
    assert summary["requests"] == 3
    assert summary["by_status"] == {"ok": 1, "error": 1, "refused": 1}
    assert summary["hosts"] == ["api.openai.com", "mohiths-brief.pages.dev"]
    assert summary["cost_inr"] == 0.0
    assert summary["seconds"] >= 0.0


def test_rows_and_costs_survive_a_whole_run(conn):
    """The ledger table itself is what an owner audits, so the columns are asserted, not implied."""
    transport(conn, opener=lambda *args: (204, {}, b"")).request("DELETE", PAGES_URL)
    row = calls(conn)[0]
    assert row["provider_id"] == "website-deploy"
    assert row["cost_inr"] == 0
    assert PAGES_URL in row["detail"]
    assert json.dumps(row, default=str).count(SECRET) == 0


# --------------------------------------------------------------------------- redaction


def test_a_pasted_header_loses_its_value_and_keeps_its_name(conn):
    """``Authorization: <redacted>`` still says which control was in the request."""
    text = http.redact("Request header: Authorization: Bearer ya29.a0AfB_completely_real\nnext line")
    assert "ya29" not in text
    assert "Authorization:" in text
    assert "next line" in text, "only the credential goes, not the finding"


def test_a_query_style_credential_is_replaced_one_token_deep(conn):
    """The sentence around it stays readable, which is the point of the precise pass going first."""
    text = http.redact("failed with access_token=ABC123XYZ and client_secret=zzz-999 after 3 tries")
    assert "ABC123XYZ" not in text and "zzz-999" not in text
    assert "after 3 tries" in text


def test_a_cli_flag_credential_is_cut_without_touching_the_rest_of_the_command():
    """Deploy commands are stored on the row, and an owner can put a key in one as a flag."""
    command = 'wrangler pages deploy --api-key=super_secret_pages_value "C:\\site\\briefs"'
    masked = http.redact(command)
    assert "super_secret_pages_value" not in masked
    assert "--api-key=<redacted>" in masked
    assert '"C:\\site\\briefs"' in masked, "the command still says what it would have run"
    # Ordinary prose about a key is a finding, not a credential, and must survive.
    assert http.redact("sort key: the cache was cold") == "sort key: the cache was cold"


def test_a_bare_literal_needs_the_value_to_be_known_not_guessed(conn):
    """The case no pattern can see: a token printed in prose. Only ``secrets`` catches it."""
    plain = f"ERROR: token {SECRET} rejected for account acct_77881122"
    assert SECRET in http.redact(plain), "the pattern pass alone would store this"
    masked = http.redact(plain, secrets=[SECRET, "acct_77881122"])
    assert SECRET not in masked and "acct_77881122" not in masked
    assert "rejected for account" in masked
    # A three-character value is too generic to mask: scrubbing "pie" out of every message would
    # destroy the report while protecting nothing. :data:`credentials.MIN_SECRET_LENGTH` is the floor.
    assert http.mask_literals("a short pie", ["pie"]) == "a short pie"


def test_a_platform_echoing_a_bearer_token_cannot_store_it(conn):
    """The transport holds the values for its own lifetime and scrubs them from what it records."""
    def opener(url, method, body, headers, timeout):
        return 401, {"content-type": "application/json"}, json.dumps(
            {"error": {"message": f"Invalid OAuth access token - {REFRESH}"}}
        ).encode()

    carrier = transport(conn, provider_id="youtube-upload", opener=opener, secrets=[REFRESH])
    response = carrier.request("GET", "https://www.googleapis.com/youtube/v3/videos")
    assert REFRESH not in response.detail
    assert REFRESH not in json.dumps(carrier.ledger())
    assert REFRESH not in calls(conn)[0]["detail"]
    assert "Invalid OAuth access token" in response.detail


def test_a_url_query_credential_is_dropped_from_a_stored_url(conn):
    """The URL goes into ``provider_calls`` too, so it is redacted on the way in."""
    carrier = transport(conn, opener=lambda *args: (200, {}, b""))
    carrier.request("GET", f"{PAGES_URL}?access_token={SECRET}&preview=1")
    blob = json.dumps(calls(conn)) + json.dumps(carrier.ledger())
    assert SECRET not in blob
    assert "access_token=<redacted>" in blob
    assert "preview=1" in blob, "a non-credential parameter is a fact worth keeping"


def test_bearer_refuses_to_build_an_unauthenticated_request():
    """An empty token would otherwise send an anonymous POST and report the platform's answer."""
    with pytest.raises(http.TransportError):
        http.bearer("")
    assert http.bearer("token-value") == {"Authorization": "Bearer token-value"}


# --------------------------------------------------------------------------- the body builders


def test_multipart_bodies_parse_back_as_they_were_written():
    """The standard library has no encoder, so the bytes are checked by parsing them again."""
    body, content_type = http.multipart_body(
        {"caption": "A brief", "metadata": json.dumps({"a": 1})},
        (("video", b"\x00\x01\x02binary", "clip.mp4"),),
    )
    boundary = content_type.split("boundary=")[1]
    assert content_type.startswith("multipart/form-data;")
    text = body.decode("utf-8", "replace")
    assert text.count(f"--{boundary}") == 4  # two fields, one file, one closer
    assert 'name="video"; filename="clip.mp4"' in text
    assert "Content-Type: video/mp4" in text, "the MIME type comes from the extension"
    assert b"\x00\x01\x02binary" in body
    assert text.endswith(f"--{boundary}--\r\n")


def test_a_content_type_comes_from_the_extension_or_says_nothing():
    """``application/octet-stream`` is the honest answer for an unknown suffix."""
    assert http.content_type_for(".md") == "text/markdown"
    assert http.content_type_for(".srt") == "application/x-subrip"
    assert http.content_type_for(".qqq") == "application/octet-stream"
    assert http.content_type_for("") == "application/octet-stream"
    assert http.content_type_for("clip") == "application/octet-stream"


def test_the_spelling_a_platform_wins_over_the_library_default():
    """The table is here for the cases where ``mimetypes`` disagrees with what the API expects."""
    assert http.content_type_for("app.js") == "application/javascript"


def test_a_video_container_is_a_video_whatever_it_is_named():
    """The upload channels decide what to offer a platform by reading this, so the map has to be wide.

    ``mimetypes`` is the fallback rather than a second table: a format the owner's renderer produces
    tomorrow should read as the video it is, while a name with no extension stays the honest unknown.
    """
    for name in ("clip.mp4", "clip.mov", "clip.webm", "clip.mkv"):
        assert http.content_type_for(name).startswith("video/"), name
    assert http.content_type_for("clip.ogv") == "video/ogg"


def test_a_response_reads_its_own_headers_case_insensitively():
    """HTTP header names are case-insensitive and so is every reader here."""
    response = http.Response(status=200, headers={"Content-Type": "application/json"},
                             body=b'{"a": 1}')
    assert response.header("content-type") == "application/json"
    assert response.header("MISSING") == ""
    assert response.json() == {"a": 1}
    assert response.as_dict()["ok"] is True
    assert response.as_dict()["bytes"] == len(b'{"a": 1}')
    broken = http.Response(status=0, body=b"not json", error="ConnectionReset")
    assert broken.ok is False
    assert broken.json() is None
    assert broken.as_dict()["error"] == "ConnectionReset"
