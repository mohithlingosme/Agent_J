"""Tests for :mod:`lexbrief.analytics.searchconsole`.

Search Console is the only route in this build that can state what search did with a page, so every
promise these tests hold is a promise about not inventing an answer:

1. **The write path decides the word.** :func:`collect` stores ``api`` and :func:`import_file``
   stores ``imported``; neither takes a ``source`` argument, so a downloaded CSV can never be entered
   as a platform answer.
2. **A number Google did not state is not stored.** A row without a CTR column yields no CTR row —
   not a computed one, not a zero.
3. **Third-party estimates are refused by column name.** ``Volume``/``Difficulty``/``Rank`` are
   reported and dropped, in CSV and in JSON alike, values included.
4. **A window total is never filed as one day.** Every request carries the ``date`` dimension, and a
   builder without it refuses.
5. **A page keeps its own address.** Two URLs this database cannot match to a stored piece are two
   rows, not one row written twice, and the summary says how many rows name a page nobody owns.
6. **Nothing costs anything and nothing leaks.** Every attempt is ledgered at ₹0, and the credential
   values are absent from every result, row and printed line — including Google's own error text,
   which quotes the request it rejected.

The autouse fixture lets no packet leave this machine for a non-loopback host, so "the token was
redacted" is an assertion about a string the adapter really produced rather than about a call that
never happened.
"""

from __future__ import annotations

import inspect
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from lexbrief.analytics import searchconsole as gsc
from lexbrief.analytics import store
from lexbrief.config import Settings
from lexbrief.distribute import http
from lexbrief.providers.registry import ProviderRegistry
from lexbrief.storage import repo

CLIENT_ID = "1234567890-abcdef.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-a_fake_client_secret_value"
REFRESH = "1//0fake-refresh-token-value-long-enough"
ACCESS = "ya29.faked-access-token-value-long-enough"
CODE = "4/0real-authorisation-code-value"
SITE = "sc-domain:mohiths-brief.example"
STAMP = "2026-12-11T09:00:00+00:00"
DAY = "2026-12-07"
PAGE = "https://mohiths-brief.example/brief/2026-12-07-ai-liability-brf_a1.md"
SECRETS = (CLIENT_ID, CLIENT_SECRET, REFRESH, ACCESS, CODE)
LOOPS = ("127.0.0.1", "localhost", "::1")


def _row(keys, **metrics):
    """One Search Analytics reply row: dimensions as a key list, numbers as named fields."""
    return {"keys": list(keys), **metrics}


def _reply(rows):
    return (
        200,
        {"Content-Type": "application/json", "X-YouTube-Quota-Remaining": "1198"},
        json.dumps({"rows": rows}).encode("utf-8"),
    )


class FakeConsole:
    """The token endpoint and the Query API, answering the way the documentation says they do.

    Every knob is an attribute so a case reads as the answer it is describing. ``seen`` holds each
    call with its headers, which is how the assertions check that a bearer token rode on the API
    calls and on nothing else.
    """

    def __init__(
        self,
        *,
        totals=(),
        slices=(),
        token_status=200,
        query_status=200,
        token_body=None,
        query_body=None,
    ):
        self.totals = list(totals)
        self.slices = list(slices)
        self.token_status = token_status
        self.query_status = query_status
        self.token_body = token_body or {
            "access_token": ACCESS,
            "refresh_token": REFRESH,
            "expires_in": 3600,
            "scope": " ".join(gsc.SCOPES),
        }
        self.query_body = query_body
        self.seen = []

    def __call__(self, url, method, body, headers, timeout):
        try:
            parsed = json.loads((body or b"").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            parsed = urllib.parse.parse_qs((body or b"").decode("utf-8", "replace"))
        self.seen.append(
            {
                "url": url,
                "method": method,
                "body": parsed,
                "headers": {str(k).lower(): str(v) for k, v in dict(headers or {}).items()},
            }
        )
        if "oauth2.googleapis.com" in url:
            return (
                self.token_status,
                {"Content-Type": "application/json"},
                json.dumps(self.token_body).encode("utf-8"),
            )
        if self.query_status != 200:
            payload = self.query_body or {
                "error": {"message": f"Search Console says no; bearer {ACCESS} rejected"}
            }
            return self.query_status, {"Content-Type": "application/json"}, json.dumps(payload).encode()
        dimensions = parsed.get("dimensions", []) if isinstance(parsed, dict) else []
        return _reply(self.slices if "query" in dimensions else self.totals)

    @property
    def api(self):
        return [call for call in self.seen if call["url"].endswith("/query")]

    @property
    def token(self):
        return [call for call in self.seen if "oauth2" in call["url"]]


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch):
    """No real socket, in either direction, except the owner's own loopback consent callback."""
    real = urllib.request.urlopen

    def guarded_transport(*args, **kwargs):  # noqa: ANN001, ARG001
        raise AssertionError("the Search Console adapter opened a real socket")

    def guarded_urlopen(url, *args, **kwargs):  # noqa: ANN001
        host = urllib.parse.urlsplit(str(getattr(url, "full_url", url))).hostname or ""
        if host in LOOPS:
            return real(url, *args, **kwargs)
        raise AssertionError(f"a test tried to fetch {host!r}; the consent page is only ever printed")

    monkeypatch.setattr(http, "_urlopen", guarded_transport)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.delenv("LEXBRIEF_GSC_CREDENTIALS", raising=False)
    monkeypatch.delenv("LEXBRIEF_GSC_SITE", raising=False)
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = repo.connect(":memory:")
    ProviderRegistry(connection).sync()
    yield connection
    connection.close()


@pytest.fixture()
def client_file(settings):
    path = settings.data_root / "gsc_client.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": CLIENT_ID,
                    "client_secret": CLIENT_SECRET,
                    "auth_uri": gsc.CONSENT_URL,
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def env(client_file):
    return {"LEXBRIEF_GSC_CREDENTIALS": str(client_file), "LEXBRIEF_GSC_SITE": SITE}


@pytest.fixture()
def authorised(settings):
    """The consent the owner gave in a browser — the one thing this code cannot do for them."""
    return gsc.save_authorisation(
        settings, {"refresh_token": REFRESH, "scopes": list(gsc.SCOPES), "granted_at": STAMP}
    )


def transport(conn, fake, settings=None, environ=None):
    return http.Transport(
        provider_id=gsc.PROVIDER_ID,
        capability="analytics",
        conn=conn,
        opener=fake,
        secrets=gsc.secrets_for(settings, environ=environ) if settings else (),
    )


def collect(conn, settings, env, fake, *, queries=True, totals=True, clock=None):
    return gsc.collect(
        conn,
        settings,
        day_from="2026-12-01",
        day_to=DAY,
        environ=env,
        totals=totals,
        queries=queries,
        carrier=transport(conn, fake, settings, env),
        clock=clock or (lambda: 1_800_000_000.0),
    )


def add_item(conn, item_id, *, slug, brief_id):
    """A published piece, with the two rows its ``brief_id`` foreign key depends on."""
    event = f"evt_{slug}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-07', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, body,"
        " review_status, publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, 'Body.', 'approved', 'published',"
        " ?, 588, ?, ?)",
        (brief_id, event, slug, STAMP, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, brief_id,"
        " current_version, locked, created_at, updated_at, archived_at)"
        " VALUES (?, 'brief', 'courts', 'x', ?, 'published', ?, 1, 0, ?, ?, '')",
        (item_id, slug, brief_id, STAMP, STAMP),
    )
    conn.commit()


def written(conn):
    return {
        (row["metric"], row["term"], row["source"]): row["value"]
        for row in conn.execute(
            "SELECT metric, term, source, value FROM analytics_observations"
        )
    }


def cells(conn):
    return [
        (row["metric"], row["value"], json.loads(row["detail_json"]))
        for row in conn.execute("SELECT metric, value, detail_json FROM analytics_observations")
    ]


# ------------------------------------------------------- what is configured, and what is printed


def test_an_unconfigured_route_says_not_connected_and_prints_the_owners_step():
    status = gsc.readiness(settings=None, environ={})

    assert status["state"] == "not_connected"
    assert status["ready"] is False
    assert status["missing"] == [gsc.GSC_CREDENTIALS_ENV, "token_store", gsc.GSC_SITE_ENV]
    # The steps come from the same declarations the adapter enforces, so what an owner reads is what
    # is checked rather than a paraphrase written for the report.
    joined = " ".join(status["setup_steps"])
    assert "Google Cloud Console" in joined
    assert gsc.GSC_CREDENTIALS_ENV in joined and gsc.GSC_SITE_ENV in joined
    assert status["documented_quota"].startswith("Search Analytics")
    assert status["cost_inr"] == 0.0


def test_collect_refuses_before_anything_is_sent_when_the_route_is_not_connected(conn, settings):
    fake = FakeConsole()

    with pytest.raises(store.AnalyticsError) as refused:
        collect(conn, settings, {}, fake)

    assert refused.value.kind == "not_connected"
    assert fake.seen == []
    assert conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 0


def test_readiness_names_the_shape_of_a_credential_never_its_value(settings, authorised, env):
    status = gsc.readiness(settings=settings, environ=env)
    printed = "\n".join(gsc.render_readiness(status)) + json.dumps(status, default=str)

    assert status["ready"] is True and status["state"] == "connected"
    for secret in (CLIENT_SECRET, REFRESH):
        assert secret not in printed
    # The property id is echoed on purpose: it is the site's own public URL, and without it a 403
    # cannot be explained to the person who has to fix it.
    assert SITE in printed


@pytest.mark.parametrize(
    ("content", "expect"),
    [
        (json.dumps({"client_id": CLIENT_ID}), "no 'installed' or 'web' object"),
        ("{not json", "not readable as JSON"),
    ],
    ids=["unwrapped", "not-json"],
)
def test_a_file_that_exists_but_is_not_a_client_file_says_so(settings, env, content, expect):
    Path(env[gsc.GSC_CREDENTIALS_ENV]).write_text(content, encoding="utf-8")

    detail = gsc.readiness(settings=settings, environ=env)["findings"][0]["detail"]

    assert expect in detail
    assert "not a file" not in detail


def test_a_configured_path_with_no_file_there_says_that_instead(settings, env):
    env[gsc.GSC_CREDENTIALS_ENV] = str(Path(env[gsc.GSC_CREDENTIALS_ENV]).with_name("gone.json"))

    detail = gsc.readiness(settings=settings, environ=env)["findings"][0]["detail"]

    assert detail == "gone.json is not a file at the configured path"


# ------------------------------------------------------------------- the write path decides the word


def test_googles_answer_and_the_owner_s_export_are_kept_apart(conn, settings, authorised, env, tmp_path):
    fake = FakeConsole(
        totals=[_row([DAY, PAGE], clicks=20, impressions=900, ctr=0.022, position=9.1)],
        slices=[_row([DAY, PAGE, "ai liability"], clicks=9, impressions=300, ctr=0.03, position=5.5)],
    )
    collected = collect(conn, settings, env, fake)
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Clicks\n{DAY},{PAGE},31\n", encoding="utf-8")
    imported = gsc.import_file(conn, path, collected_at=STAMP)

    assert collected["source"] == "api" and imported["source"] == "imported"
    assert written(conn) == {
        ("clicks", "", "api"): 20.0,
        ("impressions", "", "api"): 900.0,
        ("ctr", "", "api"): 0.022,
        ("position", "", "api"): 9.1,
        ("clicks", "ai liability", "api"): 9.0,
        ("impressions", "ai liability", "api"): 300.0,
        ("ctr", "ai liability", "api"): 0.03,
        ("position", "ai liability", "api"): 5.5,
        ("clicks", "", "imported"): 31.0,
    }
    assert collected["stored"]["created"] == 8
    assert collected["unmapped_pages"] == 2


def test_neither_entry_point_can_be_handed_a_source(conn, tmp_path):
    """A CSV cannot be entered as a platform answer, because no argument would say so."""
    path = tmp_path / "g.csv"
    path.write_text(f"Date,Page,Clicks\n{DAY},{PAGE},1\n", encoding="utf-8")

    for name in ("collect", "import_file", "import_text", "rows"):
        assert "source" not in inspect.signature(getattr(gsc, name)).parameters
    with pytest.raises(TypeError):
        gsc.import_file(conn, path, source="api")  # type: ignore[call-arg]


def test_a_missing_metric_column_stores_no_row_for_it(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Clicks,Impressions\n{DAY},{PAGE},5,200\n", encoding="utf-8")

    gsc.import_file(conn, path, collected_at=STAMP)

    assert sorted(row["metric"] for row in conn.execute("SELECT metric FROM analytics_observations")) == [
        "clicks",
        "impressions",
    ]


def test_estimate_columns_are_refused_by_name_and_their_values_never_arrive(conn, tmp_path):
    path = tmp_path / "keywordtool.csv"
    path.write_text(
        f"Date,Page,Query,Clicks,Impressions,Volume,Difficulty,Rank,CPC\n"
        f"{DAY},{PAGE},ai liability,7,180,12100,44,3,1.20\n",
        encoding="utf-8",
    )

    outcome = gsc.import_file(conn, path, collected_at=STAMP)

    assert outcome["refused_columns"] == ["Volume", "Difficulty", "Rank", "CPC"]
    assert "refused as third-party estimates" in " ".join(outcome["notes"])
    assert written(conn) == {
        ("clicks", "ai liability", "imported"): 7.0,
        ("impressions", "ai liability", "imported"): 180.0,
    }
    dumped = json.dumps(outcome, default=str) + json.dumps(
        [dict(row) for row in conn.execute("SELECT * FROM analytics_observations")], default=str
    )
    for marker in ("12100", "1.20"):
        assert marker not in dumped


def test_a_json_export_is_refused_the_same_way_as_a_csv_one(conn, tmp_path):
    path = tmp_path / "saved.json"
    path.write_text(
        json.dumps(
            {
                "dimensions": ["date", "page", "query"],
                "rows": [
                    {
                        "keys": [DAY, PAGE, "ai liability"],
                        "clicks": 4,
                        "impressions": 90,
                        "volume": 12100,
                        "difficulty": 44,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    outcome = gsc.import_file(conn, path, collected_at=STAMP)

    assert sorted(outcome["refused_columns"]) == ["difficulty", "volume"]
    assert written(conn) == {
        ("clicks", "ai liability", "imported"): 4.0,
        ("impressions", "ai liability", "imported"): 90.0,
    }


# ------------------------------------------------------------------------- a day, or a window total


def test_a_query_needs_the_date_dimension_or_the_adapter_refuses_to_store_it():
    with pytest.raises(store.AnalyticsError) as refused:
        gsc.build_request(day_from="2026-12-01", day_to=DAY, dimensions=("page", "query"))

    assert refused.value.kind == "bad_dimension"
    assert "whole window" in str(refused.value)


def test_a_dimension_this_build_has_no_metric_for_is_named_back():
    with pytest.raises(store.AnalyticsError) as refused:
        gsc.build_request(day_from="2026-12-01", day_to=DAY, dimensions=("date", "page", "city"))

    assert refused.value.kind == "bad_dimension"
    assert "city" in str(refused.value)


def test_a_backwards_window_is_refused_before_it_is_sent():
    with pytest.raises(store.AnalyticsError) as refused:
        gsc.build_request(day_from=DAY, day_to="2026-12-01")

    assert refused.value.kind == "bad_window"


def test_the_default_window_stops_where_google_has_finished_reporting():
    assert gsc.default_window("2026-12-11", days=7) == ("2026-12-02", "2026-12-08")
    assert gsc.DATA_DELAY_DAYS == 3


def test_collect_asks_two_questions_and_keeps_the_two_kinds_of_number_apart(conn, settings, authorised, env):
    add_item(conn, "itm_a1", slug="ai-liability", brief_id="brf_a1")
    fake = FakeConsole(
        totals=[_row([DAY, PAGE], clicks=20, impressions=900)],
        slices=[_row([DAY, PAGE, "ai liability"], clicks=9, impressions=300)],
    )

    collected = collect(conn, settings, env, fake)

    assert [entry["dimensions"] for entry in collected["requests"]] == [
        ["date", "page"],
        ["date", "page", "query"],
    ]
    assert all(call["body"]["dimensions"] for call in fake.api)
    assert all("date" in call["body"]["dimensions"] for call in fake.api)
    # One page's own total and one query's slice of it are different facts about the same page, so a
    # read of the totals has to be unable to pick up the slice.
    totals = store.values_for(
        conn, "clicks", platform="search", day_from="2026-12-01", day_to=DAY, totals_only=True
    )
    assert [row["value"] for row in totals] == [20.0]
    slices = store.values_for(
        conn, "clicks", platform="search", day_from="2026-12-01", day_to=DAY, terms_only=True
    )
    assert [row["value"] for row in slices] == [9.0]


# ----------------------------------------------------------------------------------- money and leaks


def test_every_attempt_is_ledgered_and_costs_nothing(conn, settings, authorised, env):
    fake = FakeConsole(totals=[_row([DAY, PAGE], clicks=3)])

    collect(conn, settings, env, fake, queries=False)

    rows = list(conn.execute("SELECT status, cost_inr, provider_id FROM provider_calls"))
    assert [row["cost_inr"] for row in rows] == [0.0, 0.0]  # one refresh, one query
    assert [row["status"] for row in rows] == ["ok", "ok"]
    assert {row["provider_id"] for row in rows} == {gsc.PROVIDER_ID}


def test_a_refused_query_stores_nothing_and_keeps_the_platform_s_own_words(conn, settings, authorised, env):
    fake = FakeConsole(query_status=403)

    with pytest.raises(store.AnalyticsError) as refused:
        collect(conn, settings, env, fake)

    assert refused.value.kind == "http_403"
    assert "Search Console says no" in str(refused.value)
    assert conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 0


def test_a_token_google_echoes_back_is_removed_before_it_reaches_anything(conn, settings, env):
    gsc.save_authorisation(settings, {"refresh_token": REFRESH})
    fake = FakeConsole(
        token_status=400,
        token_body={"error": {"message": f"Refresh token {REFRESH} for {CLIENT_SECRET} is revoked"}},
    )
    trip = transport(conn, fake, settings, env)

    with pytest.raises(store.AnalyticsError) as refused:
        collect(conn, settings, env, fake)

    printed = (
        str(refused.value)
        + json.dumps(trip.ledger(), default=str)
        + str(trip.summary())
        + "\n".join(gsc.render_readiness(gsc.readiness(settings=settings, environ=env)))
    )
    for secret in SECRETS:
        assert secret not in printed
    for row in conn.execute("SELECT detail FROM provider_calls"):
        assert not any(secret in str(row["detail"]) for secret in SECRETS)
    assert "<redacted>" in printed


def test_a_bearer_token_appears_only_in_an_authorization_header(conn, settings, authorised, env):
    fake = FakeConsole(totals=[_row([DAY, PAGE], clicks=1)])

    collect(conn, settings, env, fake, queries=False)

    assert len(fake.api) == 1
    for call in fake.api:
        assert call["headers"]["authorization"] == f"Bearer {ACCESS}"
        assert ACCESS not in call["url"]
        assert ACCESS not in json.dumps(call["body"], default=str)
    assert fake.token[0]["body"]["grant_type"] == ["refresh_token"]
    assert fake.token[0]["headers"].get("authorization") is None


def test_a_live_stored_token_is_used_without_another_refresh(conn, settings, env):
    live = (gsc.datetime.now(gsc.timezone.utc) + gsc.timedelta(seconds=3600)).isoformat(
        timespec="seconds"
    )
    gsc.save_authorisation(
        settings, {"refresh_token": REFRESH, "access_token": ACCESS, "expires_at": live}
    )
    fake = FakeConsole(totals=[_row([DAY, PAGE], clicks=1)])

    collect(conn, settings, env, fake, queries=False, clock=time.time)

    assert fake.token == []
    assert fake.api[0]["headers"]["authorization"] == f"Bearer {ACCESS}"


def test_a_token_about_to_expire_is_refreshed_before_it_is_sent(conn, settings, env):
    """The margin exists so a request never travels on a token that dies mid-flight.

    An ``expires_at`` a few seconds ahead is, literally, still in the future. Treating it as live would
    send an ``Authorization`` header Google is likely to reject, and the row-level consequence is a
    refused call recorded against the provider for no reason.
    """
    nearly = (gsc.datetime.now(gsc.timezone.utc) + gsc.timedelta(seconds=5)).isoformat(
        timespec="seconds"
    )
    gsc.save_authorisation(
        settings, {"refresh_token": REFRESH, "access_token": ACCESS, "expires_at": nearly}
    )
    fake = FakeConsole(totals=[_row([DAY, PAGE], clicks=1)])

    collect(conn, settings, env, fake, queries=False, clock=time.time)

    assert len(fake.token) == 1, f"EXPIRY_MARGIN_SECONDS is {gsc.EXPIRY_MARGIN_SECONDS}s"
    assert fake.api[0]["headers"]["authorization"] == f"Bearer {ACCESS}"


def test_a_stale_stored_token_is_refreshed_and_written_back(conn, settings, env):
    gsc.save_authorisation(
        settings, {"refresh_token": REFRESH, "access_token": "ya29.expired-value", "expires_at": STAMP}
    )
    fake = FakeConsole(totals=[_row([DAY, PAGE], clicks=1)])

    collect(conn, settings, env, fake, queries=False, clock=time.time)

    assert len(fake.token) == 1
    assert gsc.load_authorisation(settings)["access_token"] == ACCESS


# -------------------------------------------------------------------------------- the offline read


def test_the_same_query_on_the_same_page_updates_rather_than_duplicates(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Query,Clicks\n{DAY},{PAGE},ai liability,7\n", encoding="utf-8")
    gsc.import_file(conn, path, collected_at=STAMP)
    before = conn.execute("SELECT observation_id FROM analytics_observations").fetchone()[0]

    path.write_text(f"Date,Page,Query,Clicks\n{DAY},{PAGE},ai liability,11\n", encoding="utf-8")
    again = gsc.import_file(conn, path, collected_at="2026-12-12T09:00:00+00:00")

    assert again["stored"] == {"created": 0, "updated": 1, "refused": []}
    rows = list(conn.execute("SELECT observation_id, value, collected_at FROM analytics_observations"))
    assert len(rows) == 1
    assert (rows[0]["observation_id"], rows[0]["value"]) == (before, 11.0)
    assert rows[0]["collected_at"] == "2026-12-12T09:00:00+00:00"


def test_a_dry_run_maps_the_whole_file_and_writes_nothing(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Query,Clicks,Volume\n{DAY},{PAGE},ai liability,7,900\n", encoding="utf-8")

    outcome = gsc.import_file(conn, path, dry_run=True)

    assert outcome["dry_run"] is True
    assert outcome["metric_rows_ready"] == 1
    assert outcome["refused_columns"] == ["Volume"]
    assert outcome["stored"] == {"created": 0, "updated": 0, "refused": []}
    assert "nothing was written" in outcome["note"]
    assert conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 0


def test_two_pages_this_database_cannot_name_keep_two_rows(conn, tmp_path):
    """Neither URL maps to a stored piece, so the address is the only thing telling them apart.

    Before ``page`` joined the observation key these two rows had the same identity — same day, no
    item, no brief, no term, same platform, metric and source — and the file's second row overwrote
    the first. An import that quietly loses half of an export is the failure this whole module exists
    to avoid, so the assertion is on the stored column rather than on the printed detail.
    """
    first = "https://mohiths-brief.example/tag/bail/"
    second = "https://mohiths-brief.example/2024/05/an-old-piece/"
    path = tmp_path / "gsc.csv"
    path.write_text(
        f"Date,Page,Clicks\n{DAY},{first},7\n{DAY},{second},9\n", encoding="utf-8"
    )

    outcome = gsc.import_file(conn, path, collected_at=STAMP)

    assert outcome["stored"]["created"] == 2, "one row per URL, not one row overwritten"
    assert outcome["unmapped_pages"] == 2
    stored = {
        row["page"]: row["value"]
        for row in conn.execute("SELECT page, value FROM analytics_observations").fetchall()
    }
    assert stored == {first: 7.0, second: 9.0}
    assert gsc.summary(conn)["unattributed"] == 2, (
        "an owner reading the summary needs to know none of this attached to a brief"
    )


def test_a_percentage_cell_is_read_as_a_fraction_and_says_how(conn, tmp_path):
    other = "https://mohiths-brief.example/brief/other-brf_a2.md"
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,CTR\n{DAY},{PAGE},3.40%\n{DAY},{other},0.025\n", encoding="utf-8")

    outcome = gsc.import_file(conn, path, collected_at=STAMP)

    by_page = {detail["page"]: (value, detail["read_as"]) for (_m, value, detail) in cells(conn)}
    assert by_page[PAGE] == (0.034, "percent cell read as a fraction")
    assert by_page[other] == (0.025, "stated as a fraction")
    assert outcome["stored"]["created"] == 2


def test_a_cell_that_is_not_a_number_is_reported_rather_than_stored_as_zero(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Clicks,Impressions\n{DAY},{PAGE},n/a,40\n", encoding="utf-8")

    outcome = gsc.import_file(conn, path, collected_at=STAMP)

    assert [entry["kind"] for entry in outcome["skipped"]] == ["bad_value"]
    assert "not a number" in outcome["skipped"][0]["detail"]
    assert written(conn) == {("impressions", "", "imported"): 40.0}


def test_a_row_with_no_date_needs_the_day_and_names_the_row_it_refused(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Page,Query,Clicks\n{PAGE},ai liability,7\n", encoding="utf-8")

    refused = gsc.import_file(conn, path, collected_at=STAMP)
    assert [entry["kind"] for entry in refused["skipped"]] == ["bad_day"]
    assert refused["stored"]["created"] == 0

    filled = gsc.import_file(conn, path, day="2026-12-05", collected_at=STAMP)
    assert filled["stored"]["created"] == 1
    assert conn.execute("SELECT day FROM analytics_observations").fetchone()[0] == "2026-12-05"


def test_a_file_that_stores_nothing_says_the_reason_that_actually_applied(conn, tmp_path):
    """The explanation tracks the refusal, because a confident wrong one sends an owner re-exporting good CSV.

    Two empties, two different causes: a file whose only number is a column this build does not keep, and
    a file whose numbers are all fine but which carries no date and was given no ``--day``. Naming the
    first reason over the second is the mistake this test exists to catch.
    """
    no_metric = tmp_path / "notes.csv"
    no_metric.write_text(f"Date,Page,Volume\n{DAY},{PAGE},900\n", encoding="utf-8")

    outcome = gsc.import_file(conn, no_metric, collected_at=STAMP)

    assert outcome["refused_columns"] == ["Volume"]
    assert outcome["stored"]["created"] == 0
    assert "no_metric" in outcome["note"], outcome["note"]

    undated = tmp_path / "no-date.csv"
    undated.write_text("Page,Clicks\nhttps://mohiths-brief.pages.dev/post-one,9\n", encoding="utf-8")

    second = gsc.import_file(conn, undated, collected_at=STAMP)

    assert second["stored"]["created"] == 0
    assert "bad_day" in second["note"], second["note"]
    assert "no metric" not in second["note"].lower(), second["note"]


@pytest.mark.parametrize(
    ("name", "content", "kind"),
    [("empty.csv", "", "empty_file"), ("shape.json", json.dumps({"hello": "world"}), "bad_shape")],
)
def test_a_file_with_nothing_readable_in_it_is_refused_by_name(conn, tmp_path, name, content, kind):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")

    with pytest.raises(store.AnalyticsError) as refused:
        gsc.import_file(conn, path)

    assert refused.value.kind == kind


def test_a_path_that_is_not_a_file_is_refused_before_anything_is_read(conn, tmp_path):
    with pytest.raises(store.AnalyticsError) as refused:
        gsc.import_file(conn, tmp_path / "never-existed.csv")

    assert refused.value.kind == "missing_file"
    assert "never-existed.csv" in str(refused.value)


def test_a_pasted_table_leaves_no_file_behind_and_is_traced_by_name(conn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = sorted(p.name for p in Path.cwd().iterdir())

    outcome = gsc.import_text(
        conn, f"Date,Page,Clicks\n{DAY},{PAGE},4\n", name="clipboard.csv", collected_at=STAMP
    )

    assert outcome["stored"]["created"] == 1
    assert sorted(p.name for p in Path.cwd().iterdir()) == before
    # The origin names the paste, not the temporary directory it was parsed out of and deleted: a row
    # traced to a path that no longer exists is untraceable.
    assert outcome["origin"] == "clipboard.csv"
    assert conn.execute("SELECT origin FROM analytics_observations").fetchone()["origin"] == "clipboard.csv"


# ---------------------------------------------------------------------- which piece a page belongs to


def test_a_brief_id_in_the_exported_filename_is_the_strongest_match(conn):
    add_item(conn, "itm_a1", slug="ai-liability", brief_id="brf_a1")

    where = gsc.page_to_item(conn, PAGE)

    assert where["matched"] is True
    assert (where["item_id"], where["brief_id"]) == ("itm_a1", "brf_a1")
    assert where["how"] == "brief id in the exported filename"


def test_a_slug_is_tried_with_and_without_the_date_the_exporter_prepends(conn):
    add_item(conn, "itm_b2", slug="court-filing", brief_id="brf_b2")

    dated = gsc.page_to_item(conn, "https://x.example/brief/2026-12-07-court-filing.md")
    plain = gsc.page_to_item(conn, "https://x.example/brief/court-filing.md")

    assert (dated["matched"], dated["how"]) == (True, "content slug")
    assert (plain["matched"], plain["how"]) == (True, "content slug")


def test_a_page_that_matches_nothing_keeps_its_numbers_and_names_the_page(conn):
    add_item(conn, "itm_c3", slug="something-else", brief_id="brf_c3")
    unlisted = "https://mohiths-brief.example/brief/unlisted-page.md"

    outcome = gsc.import_text(
        conn, f"Date,Page,Clicks\n{DAY},{unlisted},6\n", name="unlisted.csv", collected_at=STAMP
    )

    assert outcome["unmapped_pages"] == 1
    row = conn.execute(
        "SELECT item_id, brief_id, page, detail_json FROM analytics_observations"
    ).fetchone()
    assert (row["item_id"], row["brief_id"]) == ("", "")
    assert row["page"] == unlisted, "the address is the row's identity once no piece can be named"
    detail = json.loads(row["detail_json"])
    assert detail["mapped_to_item"] is False
    assert detail["page"] == unlisted


# -------------------------------------------------------------------------------- the consent, once


def test_the_consent_page_is_printed_for_the_owner_and_never_fetched(settings, env):
    printed = []

    with pytest.raises(store.AnalyticsError) as refused:
        gsc.authorize(
            settings,
            environ=env,
            open_browser=printed.append,
            timeout=0.4,
            carrier=transport(None, FakeConsole(), settings, env),
        )

    assert refused.value.kind == "no_code"
    assert len(printed) == 1
    parsed = urllib.parse.urlparse(printed[0])
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == gsc.CONSENT_URL
    query = urllib.parse.parse_qs(parsed.query)
    assert query["scope"] == [gsc.SCOPES[0]]
    assert query["access_type"] == ["offline"]
    assert query["client_id"] == [CLIENT_ID]
    assert urllib.parse.urlparse(query["redirect_uri"][0]).hostname == "127.0.0.1"
    assert gsc.load_authorisation(settings) == {}


def test_a_client_file_without_a_secret_cannot_start_a_consent(settings, client_file, env):
    Path(env[gsc.GSC_CREDENTIALS_ENV]).write_text(
        json.dumps({"installed": {"client_id": CLIENT_ID}}), encoding="utf-8"
    )

    with pytest.raises(store.AnalyticsError) as refused:
        gsc.authorize(settings, environ=env, open_browser=lambda url: None, timeout=0.1, carrier=None)

    assert refused.value.kind == "needs_setup"
    assert "both an id and a secret" in str(refused.value)


def _consent(settings, env, fake, *, code, state_mode="match", timeout=6.0, conn=None):
    """Run :func:`authorize` while a timer plays the owner's browser clicking the redirect link.

    ``authorize`` stays on the main thread so the connection the fixtures made belongs to the thread
    that uses it; only the callback — a plain loopback HTTP GET — runs elsewhere, which is exactly
    how a real browser behaves.
    """
    answers = {}

    def browser(url):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        callback = query["redirect_uri"][0]
        given = query["state"][0] if state_mode == "match" else "not-the-state"

        def fire():
            request = callback + "?" + urllib.parse.urlencode({"code": code, "state": given})
            try:
                answers["status"] = urllib.request.urlopen(request, timeout=5).status
            except urllib.error.HTTPError as exc:
                answers["status"] = exc.code
                answers["body"] = exc.read().decode("utf-8", "replace")

        threading.Timer(0.3, fire).start()

    outcome = {}
    try:
        outcome["ok"] = gsc.authorize(
            settings,
            conn=conn,
            environ=env,
            open_browser=browser,
            timeout=timeout,
            carrier=transport(conn, fake, settings, env),
        )
    except store.AnalyticsError as exc:
        outcome["err"] = exc
    return outcome, answers


def test_a_redirect_whose_state_does_not_match_is_refused_and_stores_nothing(settings, env):
    fake = FakeConsole()

    outcome, answers = _consent(settings, env, fake, code=CODE, state_mode="wrong", timeout=3.0)

    assert answers["status"] == 400
    assert "state did not match" in answers["body"]
    assert isinstance(outcome.get("err"), store.AnalyticsError)
    assert gsc.load_authorisation(settings) == {}
    assert fake.seen == []


def test_the_owner_s_code_becomes_a_stored_authorisation_that_holds_no_code(conn, settings, env):
    fake = FakeConsole()

    outcome, _answers = _consent(settings, env, fake, code=CODE, conn=conn)
    result = outcome["ok"]
    body = gsc.token_path(settings).read_text(encoding="utf-8")

    assert sorted(json.loads(body)) == [
        "access_token",
        "expires_at",
        "granted_at",
        "property",
        "refresh_token",
        "scopes",
    ]
    assert result["has_refresh_token"] is True
    assert result["token_values_reported"] is False
    assert result["property"] == SITE
    assert result["stored_at"].endswith(gsc.TOKEN_FILENAME)
    # Two different promises, and conflating them would have made this test wrong in both directions.
    # The returned mapping is what a CLI prints, so nothing secret may be in it. The file is the
    # gitignored place the tokens are *supposed* to live, so the only thing that must never appear
    # there is the one-time code — a value that is worthless after the exchange and whose presence
    # would say the file was written from a raw callback rather than from Google's answer.
    for secret in (CODE, REFRESH, ACCESS, CLIENT_SECRET, CLIENT_ID):
        assert secret not in json.dumps(result, default=str)
    assert CODE not in body
    exchange = fake.token[0]["body"]
    assert exchange["grant_type"] == ["authorization_code"]
    assert exchange["code"] == [CODE]
    assert urllib.parse.urlparse(exchange["redirect_uri"][0]).hostname == "127.0.0.1"
    # The exchange is Google's own documented token endpoint, read from the owner's client file.
    assert fake.token[0]["url"] == "https://oauth2.googleapis.com/token"


def test_a_consent_that_never_returned_a_refresh_token_is_not_stored(settings, env):
    fake = FakeConsole(token_body={"access_token": ACCESS, "expires_in": 3600})

    outcome, _answers = _consent(settings, env, fake, code=CODE, timeout=3.0)

    assert isinstance(outcome.get("err"), store.AnalyticsError)
    assert "would" in str(outcome["err"])
    assert gsc.load_authorisation(settings) == {}


# ------------------------------------------------------------------------- what exists now, printed


def test_a_saved_export_is_told_apart_from_googles_own_answer(conn, settings, authorised, env, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(f"Date,Page,Clicks\n{DAY},{PAGE},9\n", encoding="utf-8")
    gsc.import_file(conn, path, collected_at=STAMP)

    data = gsc.summary(conn, settings=settings, environ=env)
    lines = "\n".join(gsc.render_summary(data))
    assert (data["rows"], data["reported"], data["last_day"]) == (1, 0, DAY)
    assert (data["urls"], data["unattributed"]) == (1, 1)
    assert "cannot be attributed" in lines
    assert data["connection"] == "connected", (
        "the connection state is read from the environment the caller was given, not from whatever a"
        " process happened to export: reporting not_connected beside a directory of rows sends an owner"
        " to look for credentials that are already in front of them"
    )
    assert data["worth_a_recommendation"] is False
    assert "No recommendation should be made on this channel yet" in lines

    collect(conn, settings, env, FakeConsole(totals=[_row([DAY, PAGE], clicks=20)]), queries=False)
    after = gsc.summary(conn, settings=None)
    assert (after["rows"], after["reported"]) == (2, 1)
    assert after["connection"] == "not_checked"


def test_a_per_query_row_is_counted_separately_so_a_slice_is_not_a_total(conn, tmp_path):
    path = tmp_path / "gsc.csv"
    path.write_text(
        f"Date,Page,Query,Clicks\n{DAY},{PAGE},ai liability,7\n{DAY},{PAGE},,20\n", encoding="utf-8"
    )
    gsc.import_file(conn, path, collected_at=STAMP)

    data = gsc.summary(conn)

    assert (data["rows"], data["query_rows"]) == (2, 1)
    assert "1 per-query" in "\n".join(gsc.render_summary(data))


def test_the_export_report_prints_what_it_refused(conn, tmp_path):
    path = tmp_path / "mixed.csv"
    path.write_text(f"Date,Page,Clicks,Volume\n{DAY},https://x.example/n,3,900\n", encoding="utf-8")

    lines = "\n".join(gsc.render_export(gsc.import_file(conn, path, collected_at=STAMP)))

    assert "[source: imported]" in lines
    assert "columns read:" in lines
    assert "refused as third-party estimates" in lines
    assert "Volume" in lines


def test_the_window_report_prints_one_line_per_request(conn, settings, authorised, env):
    fake = FakeConsole(
        totals=[_row([DAY, PAGE], clicks=20)], slices=[_row([DAY, PAGE, "ai liability"], clicks=9)]
    )

    collected = collect(conn, settings, env, fake)
    lines = "\n".join(gsc.render_export(collected))

    assert "window 2026-12-01..2026-12-07" in lines
    assert "[source: api]" in lines
    assert "date, page: 1 row(s) back, 1 metric(s) stored" in lines
