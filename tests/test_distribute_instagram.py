"""Tests for :mod:`lexbrief.distribute.instagram`.

This channel is the one where "it worked" is hardest to establish honestly, because the platform
never receives a file: Instagram is handed a URL and goes and fetches the picture itself. The promises
these tests hold are therefore mostly about the difference between *believing* and *knowing*:

1. **A card nobody fetched is not a publish.** The image URL is read back from the deployed site before
   a container is created, and a 404 defers the push without contacting Meta at all.
2. **The allowance is the platform's number or nothing.** ``quota_usage`` and its own ``config`` are read
   from the limit endpoint; a spent allowance defers, an unread one does not stop the push, and the
   documented 100-per-day figure never appears as though it had been measured.
3. **Two calls, one press.** Container then ``media_publish`` then the read-back are three requests and
   exactly one attempt on the ledger.
4. **The address is Meta's.** ``url`` comes from the media object's ``permalink``; an id with no
   permalink is published-unverified, and a read-back that disagrees about the words is not verified.
5. **A credential appears nowhere.** The token rides in the form body and the query string, and never in
   a row, a report or a returned structure — including when Meta pastes it into its own error message.
6. **The catalogue's ``manual`` is honoured in both directions.** An unattended run refuses; an owner's
   press goes through, because a manual channel is exactly what a person's explicit action is for.
7. **The words are LexBrief's words.** Caption from the pack, the override or the headline, in that
   order, with the hashtags appended and every cut reported.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import controls, credentials, http, instagram, store
from lexbrief.providers.catalogue import NOT_EXPOSED
from lexbrief.providers.registry import ProviderRegistry
from lexbrief.storage.repo import connect

HEADLINE = "Supreme Court hears the first AI liability case"
CAPTION = "The court spent four hours on who is liable when a model is wrong."
ACCOUNT = "17841400000000000"
TOKEN = "IGQVJZDfake-long-lived-access-token-value"
CONTAINER = "17900000000000001"
CHILD = "17900000000000009"
MEDIA = "17900000000000002"
PERMALINK = "https://www.instagram.com/p/CfakeCode/"
SITE = "https://mohiths-brief.pages.dev"
STAMP = "2026-12-12T09:00:00+00:00"
PACK_STAMP = "2026-12-12t09-00-00"
TAGS = ["#supremecourt", "#ailiability"]
SECRETS = (TOKEN,)
CARD_BYTES = 204_800


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    """An empty v5 database with the catalogue synced, so state and quota have rows to land on."""
    connection = connect(":memory:")
    ProviderRegistry(connection).sync()
    yield connection
    connection.close()


@pytest.fixture()
def env():
    return {
        credentials.IG_USER_ENV: ACCOUNT,
        credentials.IG_TOKEN_ENV: TOKEN,
        credentials.PUBLIC_BASE_ENV: SITE,
    }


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
    return add_brief(conn, "brf_i1")


def make_pack(
    settings,
    *,
    brief_id="brf_i1",
    caption=CAPTION,
    tags=("supremecourt", "ailiability"),
    cards=("post.jpg",),
    deployed=True,
):
    """A pack on disk exactly as the social module writes one, plus its deployed copy.

    ``cards`` are the names inside ``ready/``; ``deployed`` controls whether the same files are also in
    the export directory the website channel pushes, which is the difference between a card Instagram
    can fetch and one that only exists on this laptop.
    """
    from lexbrief.social.common import instagram_root, pack_slug

    directory = instagram_root(settings) / pack_slug(brief_id) / PACK_STAMP
    (directory / "ready").mkdir(parents=True, exist_ok=True)
    (directory / "images").mkdir(parents=True, exist_ok=True)
    pack = {
        "pack_id": f"{pack_slug(brief_id)}/{PACK_STAMP}",
        "brief_id": brief_id,
        "headline": HEADLINE,
        "created_at": STAMP,
        "caption": caption,
        "hashtags": [f"#{t.lstrip('#')}" for t in tags],
        "alt_text": "A courthouse corridor.",
        "images": [{"name": "card-1.jpg", "width": 1080, "height": 1080}],
        "status": "ready",
    }
    (directory / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
    for name in cards:
        (directory / "ready" / name).write_bytes(b"J" * 1024)
    (directory / "chosen.json").write_text(
        json.dumps({"pack_id": pack["pack_id"], "image": "card-1.jpg"}), encoding="utf-8"
    )
    if deployed:
        from lexbrief.deploy import exports_directory

        folder = (
            exports_directory(settings)
            / instagram.ASSET_ROOT
            / pack["pack_id"].replace("/", "-")
        )
        folder.mkdir(parents=True, exist_ok=True)
        for name in cards:
            (folder / name).write_bytes(b"J" * CARD_BYTES)
    return directory


# ---------------------------------------------------------------------------- the endpoints


def test_the_endpoint_is_the_one_meta_documents_and_no_other_host():
    """The version is a named constant with an override, not a string buried in a URL."""
    assert instagram.graph_root({}) == "https://graph.instagram.com/v27.0"
    assert instagram.graph_root(
        {"LEXBRIEF_IG_GRAPH_HOST": "graph.facebook.com", "LEXBRIEF_IG_API_VERSION": "v26.0"}
    ) == "https://graph.facebook.com/v26.0"


def test_a_host_that_is_not_graph_is_refused_before_anything_is_built():
    with pytest.raises(store.DistributionError) as excinfo:
        instagram.graph_root({"LEXBRIEF_IG_GRAPH_HOST": "https://webhook.example.com"})
    assert "not one of the two Graph hosts" in str(excinfo.value)
    assert excinfo.value.kind == "needs_setup"


def test_the_channel_is_declared_manual_and_says_so():
    """The catalogue, not a comment, decides — so flipping the row changes the behaviour."""
    assert instagram.automation_allowed() is False


def test_the_urls_are_built_from_the_account_the_owner_configured():
    root = instagram.graph_root({})
    assert instagram.media_endpoint(root, ACCOUNT).endswith(f"/{ACCOUNT}/media")
    assert instagram.publish_endpoint(root, ACCOUNT).endswith(f"/{ACCOUNT}/media_publish")
    assert instagram.limit_endpoint(root, ACCOUNT).endswith("/content_publishing_limit")
    assert instagram.object_endpoint(root, MEDIA) == f"{root}/{MEDIA}"


# ------------------------------------------------------------------------------------ the plan


def test_an_unconfigured_channel_reports_what_is_missing_without_touching_anything(
    settings, conn, brief, monkeypatch
):
    """``plan`` is panel material: it may read the disk but must not open a socket or write a row."""
    def no_socket(*args, **kwargs):  # noqa: ANN001 - the point is that it is never called
        raise AssertionError("plan reached the network")

    monkeypatch.setattr(http, "_urlopen", no_socket)
    values = instagram.plan(settings, brief_id=brief, environ={}, conn=conn)
    assert values["ready"] is False
    assert values["summary"].startswith("not configured")
    assert credentials.IG_USER_ENV in values["summary"]
    assert " ".join(values["setup_steps"])
    assert values["cost_inr"] == 0.0
    assert values["media"]["urls"] == []
    assert store.get(conn, "instagram", brief) is None
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 0


def test_a_configured_channel_previews_the_words_without_sending_them(settings, env, brief, conn):
    make_pack(settings)
    values = instagram.plan(settings, brief_id=brief, environ=env, conn=conn)
    assert values["ready"] is True
    assert values["media"]["source"] == "pack"
    assert values["media"]["urls"] == [
        f"{SITE}/brief/{instagram.ASSET_ROOT}/brf_i1-{PACK_STAMP}/post.jpg"
    ]
    assert values["media"]["files"][0]["exists"] is True
    assert values["caption"].startswith(CAPTION)
    assert values["caption_source"] == "pack"
    assert values["media_type"] == "IMAGE"
    assert values["manual_only"] is True and values["automatic"] is False
    assert values["depends_on"] == "website"
    # The documented allowance is quoted as documentation; the measured one only ever comes from quota().
    assert "100 API-published posts" in values["quota_documented"]


def test_the_plan_names_the_token_as_set_and_never_prints_it(settings, env, brief, conn):
    make_pack(settings)
    values = instagram.plan(settings, brief_id=brief, environ=env, conn=conn)
    assert values["account"] == {"user_id": ACCOUNT, "token": "set in the environment"}
    assert TOKEN not in json.dumps(values, default=str)


def test_a_plan_without_a_database_says_why_rather_than_inventing_a_preview(settings, env):
    values = instagram.plan(settings, brief_id="brf_i1", environ=env)
    assert values["brief"]["available"] is False
    assert values["brief"]["why"].startswith("no database was given")


def test_a_brief_that_was_never_approved_is_reported_not_shipped(settings, env, conn):
    add_brief(conn, "brf_nope", review="pending")
    values = instagram.plan(settings, brief_id="brf_nope", environ=env, conn=conn)
    assert values["brief"]["available"] is False
    assert "only a successful brief that the owner approved" in values["brief"]["why"]


# ----------------------------------------------------------------------------------- the words


def test_the_caption_and_the_hashtags_meet_in_one_field(settings, brief, conn, env):
    """The ready folder keeps them apart because a person copies two files; the API has one field."""
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(settings, piece, pack, environ=env)
    assert words["source"] == "pack"
    assert words["text"].startswith(CAPTION)
    assert "#supremecourt #ailiability" in words["text"]
    assert any("hashtag" in note for note in words["notes"])


def test_an_owner_override_beats_the_pack(settings, brief, conn, env):
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(
        settings, piece, pack, caption="Posted by hand, with these words.", environ=env
    )
    assert words["source"] == "override"
    assert words["text"].startswith("Posted by hand")


def test_the_environment_override_beats_the_pack_too(settings, brief, conn, env):
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(
        settings, piece, pack, environ={**env, instagram.CAPTION_ENV: "From the environment."}
    )
    assert words["text"].startswith("From the environment")


def test_with_no_caption_anywhere_the_headline_is_used_and_says_so(settings, brief, conn, env):
    make_pack(settings, caption="", tags=())
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(settings, piece, pack, environ=env)
    assert words["text"] == HEADLINE
    assert words["source"] == "headline"
    assert any("headline was used" in note for note in words["notes"])


def test_tags_already_in_the_caption_are_not_doubled(settings, brief, conn, env):
    make_pack(settings, caption=f"{CAPTION}\n\n#supremecourt #ailiability")
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(settings, piece, pack, environ=env)
    assert words["text"].count("#supremecourt") == 1
    assert words["notes"] == []


def test_a_caption_past_the_platform_limit_is_cut_and_the_cut_reported(settings, brief, conn, env):
    make_pack(settings, caption="word" * 1200, tags=())
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    words = instagram.caption_plan(settings, piece, pack, environ=env)
    assert words["characters"] == instagram.CAPTION_LIMIT
    assert any(f"{instagram.CAPTION_LIMIT} characters" in note for note in words["notes"])


def test_hashtags_a_bare_list_get_the_marker_they_need(settings, brief, conn, env):
    make_pack(settings, tags=("supremecourt",))
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    pack["hashtags"] = ["supremecourt"]
    words = instagram.caption_plan(settings, piece, pack, environ=env)
    assert "#supremecourt" in words["text"]


# -------------------------------------------------------------------------------- the picture


def test_the_card_name_comes_from_the_ready_folder_not_from_a_guess(
    settings, conn, brief, env
):
    """The pack lists images it was offered; the URL is built from the file that was actually written."""
    make_pack(settings, cards=("post.png",))
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ=env)
    assert instagram.ready_files(settings, pack) == ["post.png"]
    values = instagram.image_plan(settings, piece, pack, environ=env)
    assert values["urls"] == [f"{SITE}/brief/{instagram.ASSET_ROOT}/brf_i1-{PACK_STAMP}/post.png"]
    assert values["files"][0]["exists"] is True
    assert Path(values["files"][0]["local"]).read_bytes() == b"J" * CARD_BYTES


def test_a_pack_that_records_its_own_ready_folder_is_read_from_there(settings, tmp_path):
    """``build_ready_pack`` hands back a directory; a pack found by listing does not carry one.

    The two shapes matter because the panel uses the first and the CLI uses the second, and a
    ``ready_files`` that only understood one would report "no ready folder" for every other pack.
    """
    folder = tmp_path / "ready-here"
    folder.mkdir()
    (folder / "post.webp").write_bytes(b"W" * 32)
    (folder / "caption.txt").write_text("not a card", encoding="utf-8")
    pack = {"directory": str(tmp_path / "nowhere"), "ready_dir": str(folder)}
    assert instagram.ready_files(settings, pack) == ["post.webp"]
    assert instagram.ready_files(settings, {"directory": str(tmp_path)}) == []


def test_a_pack_with_no_ready_folder_is_reported_as_such(settings, env, tmp_path):
    from lexbrief.social.common import instagram_root, pack_slug

    directory = instagram_root(settings) / pack_slug("brf_i1") / PACK_STAMP
    directory.mkdir(parents=True)
    (directory / "pack.json").write_text(
        json.dumps({"pack_id": f"brf_i1/{PACK_STAMP}", "brief_id": "brf_i1", "caption": CAPTION}),
        encoding="utf-8",
    )
    piece = instagram.pieces.from_mapping(
        {"brief_id": "brf_i1", "status": "ok", "review_status": "approved", "headline": HEADLINE}
    )
    pack = instagram.pack_for_brief(settings, "brf_i1", environ=env)
    values = instagram.image_plan(settings, piece, pack, environ=env)
    assert values["urls"] == []
    assert "no ready folder" in values["why"]


def test_no_public_origin_means_no_url_rather_than_a_made_up_one(settings, brief, conn):
    """The whole channel depends on the site's address; guessing one would publish a lie."""
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    pack = instagram.pack_for_brief(settings, brief, environ={})
    values = instagram.image_plan(settings, piece, pack, environ={})
    assert values["urls"] == []
    assert credentials.PUBLIC_BASE_ENV in values["why"]
    assert values["files"] and values["files"][0]["exists"] is True


def test_an_explicit_url_list_is_the_owner_saying_so(settings, brief, conn, env):
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    values = instagram.image_plan(
        settings, piece, {}, urls=[f"{SITE}/other-a.jpg", f"{SITE}/other-b.jpg"], environ=env
    )
    assert values["source"] == "override"
    assert len(values["urls"]) == 2


def test_the_environment_can_name_the_card_instead_of_the_pack(settings, brief, conn, env):
    make_pack(settings)
    piece = instagram.pieces.load(conn, brief)
    values = instagram.image_plan(
        settings,
        piece,
        {},
        environ={**env, instagram.IMAGE_URLS_ENV: f"{SITE}/a.jpg, {SITE}/b.jpg"},
    )
    assert [Path(u).name for u in values["urls"]] == ["a.jpg", "b.jpg"]


# ------------------------------------------------------------------------ the fake platform API


class FakeGraph:
    """Graph's four endpoints, answering the way the documentation says they do.

    Every knob is an attribute so a case reads as the answer it is describing. ``seen`` records each
    request — method, host, path, query and form fields — which is how the assertions check that the
    token travelled in the body of a POST and never in a stored URL, that a carousel child carried
    ``is_carousel_item`` without a caption, and that a refused card means no call to Meta at all.
    """

    def __init__(self) -> None:
        self.image_status = 200
        self.image_headers = {
            "content-type": "image/jpeg",
            "content-length": str(CARD_BYTES),
        }
        self.image_method = "HEAD"
        self.head_refuses = False
        self.limit_body = {
            "data": [
                {"quota_usage": 1, "config": {"quota_total": 100, "quota_duration": 86400}}
            ]
        }
        self.limit_headers = {"x-app-usage": '{"call":0.02,"total_cputime":0.01}'}
        self.reject_image = None
        self.reject_media = None
        self.reject_publish = None
        self.reject_object = None
        self.reject_limit = None
        self.no_container_id = False
        self.no_media_id = False
        self.no_permalink = False
        self.object_caption = None
        self.object_id = None
        self.seen: list[dict] = []
        self.caption_sent = ""

    # -- helpers -------------------------------------------------------------
    def record(self, url, method, body, headers):
        parts = urllib.parse.urlsplit(str(url))
        lower = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
        form = {}
        if body:
            try:
                form = dict(urllib.parse.parse_qsl((body or b"").decode("utf-8")))
            except (UnicodeDecodeError, ValueError):
                form = {}
        entry = {
            "method": method,
            "host": (parts.hostname or "").lower(),
            "path": parts.path,
            "query": dict(urllib.parse.parse_qsl(parts.query)),
            "form": form,
            "headers": lower,
        }
        self.seen.append(entry)
        return entry, parts, form

    def tokenless(self, form, query):
        return not (form.get("access_token") or query.get("access_token"))

    def json(status, payload, headers=None):  # noqa: N805 - a tiny namespace, not a method
        return (
            status,
            {"content-type": "application/json", **(headers or {})},
            json.dumps(payload).encode("utf-8"),
        )

    def error(self, message, status=400, extra=None):
        return FakeGraph.json(
            status,
            {"error": {"message": message, "type": "OAuthException", "code": 190, **(extra or {})}},
        )

    # -- the transport seam --------------------------------------------------
    def __call__(self, url, method, body, headers, timeout):
        entry, parts, form = self.record(url, method, body, headers)
        if parts.hostname and parts.hostname.endswith("pages.dev"):
            if self.reject_image:
                return self.reject_image
            if method == "HEAD":
                # ``head_refuses`` models the static hosts that answer HEAD with 405 and GET with 200.
                if self.head_refuses:
                    return (405, {"content-type": "text/plain"}, b"")
                return (self.image_status, self.image_headers, b"")
            return (self.image_status, self.image_headers, b"J" * CARD_BYTES)
        if parts.hostname not in ("graph.instagram.com", "graph.facebook.com"):
            return self.error(f"unrouted host {parts.hostname}")
        if self.tokenless(form, entry["query"]):
            # Meta echoing a token back in its own message is the case the scrubbing exists for.
            return self.error(f"Missing access token; header had Authorization: Bearer {TOKEN}")
        if parts.path.endswith("/content_publishing_limit"):
            return self.reject_limit or FakeGraph.json(200, self.limit_body, self.limit_headers)
        if parts.path.endswith("/media_publish"):
            if self.reject_publish:
                return self.reject_publish
            if self.no_media_id:
                return FakeGraph.json(200, {"not_id": "here"})
            return FakeGraph.json(200, {"id": MEDIA})
        if parts.path.endswith("/media"):
            if self.reject_media:
                return self.reject_media
            if str(form.get("is_carousel_item")) == "true":
                return FakeGraph.json(200, {"id": CHILD})
            self.caption_sent = str(form.get("caption") or "")
            if self.no_container_id:
                return FakeGraph.json(200, {})
            return FakeGraph.json(200, {"id": CONTAINER})
        # A bare object id is the read-back.
        if self.reject_object:
            return self.reject_object
        # A media object read back echoes the caption that was sent, which is what Graph does: the
        # hashtags are part of the post's text, not metadata beside it.
        data = {
            "id": self.object_id or MEDIA,
            "media_type": "IMAGE",
            "timestamp": STAMP,
            "caption": self.caption_sent if self.object_caption is None else self.object_caption,
        }
        if not self.no_permalink:
            data["permalink"] = PERMALINK
        return FakeGraph.json(200, data)

    # -- reading the record back --------------------------------------------
    def hosts(self):
        return [entry["host"] for entry in self.seen]

    def graph(self):
        return [entry for entry in self.seen if entry["host"].startswith("graph.")]

    def forms(self, suffix):
        return [
            entry["form"]
            for entry in self.seen
            if entry["method"] == "POST" and entry["path"].endswith(suffix)
        ]


@pytest.fixture()
def graph():
    return FakeGraph()


def carrier(conn, opener, *, secrets=(), item_id=""):
    return http.Transport(
        provider_id=instagram.PROVIDER_ID,
        capability="publish",
        conn=conn,
        item_id=item_id,
        opener=opener,
        secrets=tuple(secrets) or SECRETS,
    )


def push(conn, settings, *, env=None, graph=None, brief_id="brf_i1", **kw):
    environ = dict(env if env is not None else {})
    return instagram.publish(
        conn,
        settings,
        brief_id=brief_id,
        environ=environ,
        transport=carrier(conn, graph, item_id="") if graph is not None else None,
        **kw,
    )


# ------------------------------------------------------------------------- the ladder's refusals


def test_the_master_pause_holds_before_anything_is_asked(conn, settings, env, graph, brief):
    make_pack(settings)
    controls.pause(conn, actor="owner", reason="weekend")
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "held"
    assert "master pause is on" in result.detail
    assert store.get(conn, "instagram", brief)["attempts"] == 0
    assert graph.seen == []


def test_a_channel_with_no_credentials_defers_with_the_commands_not_an_error(conn, settings, brief):
    result = push(conn, settings, env={})
    row = store.get(conn, "instagram", brief)
    assert result.state == "deferred"
    assert credentials.IG_TOKEN_ENV in result.detail
    assert result.error == row["error"]
    assert row["attempts"] == 0, "reaching for nothing is not an attempt"


def test_an_unattended_run_refuses_because_the_catalogue_says_manual(
    conn, settings, env, graph, brief
):
    """The owner may opt the channel in and still be refused: ``manual`` is a platform fact."""
    make_pack(settings)
    controls.set_automatic(
        conn, "instagram", enabled=True, actor="owner", confirm=True, reason="testing"
    )
    result = push(conn, settings, env=env, graph=graph, automatic=True)
    assert result.state == "deferred"
    assert "manual route" in result.error
    assert "advanced access" in result.detail.lower()
    assert graph.seen == []


def test_an_owner_press_on_the_same_manual_channel_does_go_out(conn, settings, env, graph, brief):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published" and result.ok is True


def test_a_brief_the_owner_never_approved_raises_rather_than_publishing(conn, settings, env):
    add_brief(conn, "brf_lock", review="pending")
    with pytest.raises(store.DistributionError) as excinfo:
        push(conn, settings, env=env, graph=FakeGraph(), brief_id="brf_lock")
    assert excinfo.value.kind == "not_approved"
    assert store.get(conn, "instagram", "brf_lock") is None


# ------------------------------------------------------------------------- the reachability check


def test_the_card_is_fetched_before_meta_is_asked(conn, settings, env, graph, brief):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    assert result.ok is True
    assert graph.hosts()[0] == "mohiths-brief.pages.dev"
    assert graph.seen[0]["method"] == "HEAD"
    assert [e["host"] for e in graph.graph()][0].startswith("graph.")


def test_a_card_that_is_not_up_yet_defers_the_publish_and_never_reaches_meta(
    conn, settings, env, graph, brief
):
    """The load-bearing refusal: a container built on a 404 publishes an error, not a post."""
    make_pack(settings)
    graph.reject_image = (404, {"content-type": "text/html"}, b"404 not found")
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "deferred"
    assert "does not answer" in result.detail
    assert "push website" in result.detail
    assert [e for e in graph.seen if e["host"].startswith("graph.")] == []
    assert store.get(conn, "instagram", brief)["attempts"] == 0


def test_a_site_on_a_host_that_is_not_allowed_tells_the_owner_which_one_it_wants(
    conn, settings, env, brief
):
    """Policy stops the probe before the socket, and the finding has to name the fix."""
    make_pack(settings)
    result = push(
        conn,
        settings,
        env={**env, credentials.PUBLIC_BASE_ENV: "https://intranet.example.net"},
        graph=FakeGraph(),
    )
    assert result.state == "deferred"
    assert "allow-list" in result.detail
    assert credentials.PUBLIC_BASE_ENV in result.detail


def test_a_head_the_host_refuses_falls_back_to_one_get(conn, settings, env, graph, brief):
    """Some static hosts answer HEAD with 405; the card is still worth checking before shipping it."""
    make_pack(settings)
    graph.head_refuses = True
    result = push(conn, settings, env=env, graph=graph)
    card = f"/brief/{instagram.ASSET_ROOT}/brf_i1-{PACK_STAMP}/post.jpg"
    looks = [(e["method"], e["path"]) for e in graph.seen if e["host"].endswith("pages.dev")]
    assert looks == [("HEAD", card), ("GET", card)], "one fallback, not a loop"
    assert result.state == "published"
    assert graph.graph()[0]["path"].endswith("/content_publishing_limit")


def test_a_host_that_refuses_both_methods_defers_after_the_single_fallback(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.head_refuses = True
    graph.image_status = 405
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "deferred"
    assert "does not answer" in result.detail
    looks = [e["method"] for e in graph.seen if e["host"].endswith("pages.dev")]
    assert looks == ["HEAD", "GET"]
    assert graph.graph() == [], "Meta is not asked to fetch a card this build could not fetch"
    assert store.get(conn, "instagram", brief)["attempts"] == 0


# ------------------------------------------------------------------------------ the two calls


def test_one_image_is_a_container_then_publish_then_a_read_back(conn, settings, env, graph, brief):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    assert [entry["method"] for entry in graph.graph()] == ["GET", "POST", "POST", "GET"]
    paths = [entry["path"] for entry in graph.graph()]
    assert paths[0].endswith("/content_publishing_limit")
    assert paths[1].endswith("/media")
    assert paths[2].endswith("/media_publish")
    assert paths[3] == f"/v27.0/{MEDIA}"
    assert result.state == "published" and result.verified is True


def test_the_container_carries_the_url_the_owner_can_see_and_the_words_sent(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    body = graph.forms("media")[-1]
    assert body["image_url"] == f"{SITE}/brief/{instagram.ASSET_ROOT}/brf_i1-{PACK_STAMP}/post.jpg"
    assert body["caption"].startswith(CAPTION)
    assert "is_carousel_item" not in body
    assert body["access_token"] == TOKEN, "the token belongs in the body, not in a stored URL"


def test_a_single_image_uses_one_attempt_and_three_calls_below_it(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    row = store.get(conn, "instagram", brief)
    assert row["attempts"] == 1, "four requests carrying one press is one attempt"
    assert row["state"] == "published" and row["verified"] == 1


def test_a_carousel_creates_each_child_then_a_parent_that_names_them(
    conn, settings, env, graph, brief
):
    make_pack(settings, cards=("post-1.jpg", "post-2.jpg"))
    result = push(conn, settings, env=env, graph=graph)
    bodies = graph.forms("media")
    assert len(bodies) == 3, "two children and a parent"
    assert [b.get("is_carousel_item") for b in bodies[:2]] == ["true", "true"]
    assert all("caption" not in b for b in bodies[:2]), "a child carries no text"
    parent = bodies[-1]
    assert parent["media_type"] == "CAROUSEL"
    assert parent["children"] == f"{CHILD},{CHILD}"
    assert parent["caption"].startswith(CAPTION)
    assert result.media_type == "CAROUSEL"
    assert len(result.images) == 2


def test_the_publish_is_only_a_draft_until_media_publish_answers(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.reject_publish = graph.error("The image could not be fetched", status=400)
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "failed"
    assert result.container_id == CONTAINER
    assert result.media_id == ""
    assert "image could not be fetched" in result.detail
    row = store.get(conn, "instagram", brief)
    assert row["state"] == "failed" and row["url"] == "" and row["attempts"] == 1


def test_a_refused_container_never_reaches_the_publish_call(conn, settings, env, graph, brief):
    make_pack(settings)
    graph.reject_media = graph.error("Unsupported get request. Object with ID does not exist", 404)
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "failed"
    assert "container could not be created" in result.error
    assert graph.forms("media_publish") == []


def test_an_answer_with_no_container_id_is_not_recorded_as_a_draft(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.no_container_id = True
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "failed" and result.container_id == ""


def test_an_answer_with_no_media_id_is_published_by_nobody(conn, settings, env, graph, brief):
    make_pack(settings)
    graph.no_media_id = True
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "failed"
    assert "did not return a media id" in result.error
    assert store.get(conn, "instagram", brief)["state"] == "failed"


# ------------------------------------------------------------------------- what counts as proof


def test_the_permalink_is_the_only_address_stored_and_it_comes_from_meta(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    row = store.get(conn, "instagram", brief)
    assert result.url == PERMALINK == row["url"]
    assert result.media_id == MEDIA == row["external_id"]
    assert row["published_at"]
    assert f"instagram.com/p/{MEDIA}" not in json.dumps(row), "an id was never turned into an address"


def test_a_media_object_with_no_permalink_is_published_but_unverified(
    conn, settings, env, graph, brief
):
    """An id is not an address. The row has to show the difference."""
    make_pack(settings)
    graph.no_permalink = True
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published" and result.verified is False
    assert result.url == ""
    row = store.get(conn, "instagram", brief)
    assert row["verified"] == 0 and row["external_id"] == MEDIA
    assert "without a permalink" in result.detail


def test_a_read_back_that_disagrees_about_the_words_is_not_verified(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.object_caption = "Something else entirely is written on this post."
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published" and result.verified is False
    assert "not the words this build sent" in result.detail


def test_a_read_back_of_a_different_record_is_not_verified(conn, settings, env, graph, brief):
    make_pack(settings)
    graph.object_id = "17900000000000099"
    result = push(conn, settings, env=env, graph=graph)
    assert result.verified is False
    assert "rather than the" in result.detail


def test_a_media_object_that_echoes_no_caption_is_still_a_live_post(
    conn, settings, env, graph, brief
):
    """Silence about the words is not disagreement about them; the permalink is the proof."""
    make_pack(settings)
    graph.object_caption = ""
    result = push(conn, settings, env=env, graph=graph)
    assert result.verified is True
    assert "echoed no caption" in result.detail


def test_a_refused_read_back_leaves_the_publish_recorded_and_unverified(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.reject_object = graph.error("Error validating application", status=400)
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published" and result.verified is False
    assert "Error validating application" in result.detail


def test_a_read_back_with_no_token_says_the_api_was_not_asked(conn, settings, env, graph):
    check = instagram.verify_publish(conn, MEDIA, transport=None, environ={})
    assert check == {
        "checked": False,
        "verified": False,
        "detail": "no access token was given, so the read-back was never attempted",
    }


def test_verifying_nothing_is_honest_about_having_nothing_to_read():
    assert instagram.verify_publish(None, "")["detail"] == "no media id to read back"


# ------------------------------------------------------------------------------------ the quota


def test_the_allowance_is_read_from_the_response_and_quoted_as_the_platform_words(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    values = instagram.quota(conn, settings=settings, environ=env, transport=carrier(conn, graph))
    assert values["checked"] is True and values["spent"] is False
    assert values["used"] == 1 and values["total"] == 100 and values["window_seconds"] == 86400
    assert values["reported"] == "quota_usage=1 of 100 per 86400s"
    assert "the API says quota_usage=1" in values["detail"]


def test_a_spent_allowance_defers_the_publish_before_the_container_exists(
    conn, settings, env, graph, brief
):
    """Free-tier discipline: the platform's own count stops this build, and it says whose number it is."""
    make_pack(settings)
    graph.limit_body = {
        "data": [{"quota_usage": 100, "config": {"quota_total": 100, "quota_duration": 86400}}]
    }
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "deferred"
    assert "allowance is spent" in result.error
    assert graph.forms("media") == []
    row = store.get(conn, "instagram", brief)
    assert row["attempts"] == 1, "Meta was contacted, so the attempt is real"
    assert row["state"] == "deferred"


def test_an_allowance_the_platform_does_not_state_never_stops_a_publish(
    conn, settings, env, graph, brief
):
    """An unread number is not a reason to refuse — refusing on it would be inventing a limit."""
    make_pack(settings)
    graph.limit_body = {"data": []}
    values = instagram.quota(conn, settings=settings, environ=env, transport=carrier(conn, graph))
    assert values["checked"] is True and values["spent"] is False
    assert values["used"] == "" and values["total"] == ""
    assert "without a usage figure" in values["detail"]
    assert "100" not in values["detail"], "the documented figure never poses as a measurement"
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published"
    assert graph.forms("media") != []


def test_a_refused_limit_endpoint_records_the_failure_without_inventing_a_number(
    conn, settings, env, graph
):
    graph.reject_limit = graph.error("(#392) You must confirm your Instagram professional account", 400)
    values = instagram.quota(conn, settings=settings, environ=env, transport=carrier(conn, graph))
    assert values["checked"] is True and values["spent"] is False
    assert "confirm your Instagram professional account" in values["detail"]
    assert values["used"] == ""


def test_the_limit_is_not_asked_without_an_account_and_a_token(conn, settings, graph):
    values = instagram.quota(conn, settings=settings, environ={}, transport=None)
    assert values["checked"] is False
    assert values["reported"] == NOT_EXPOSED
    assert graph.seen == []


def test_graphs_own_usage_header_is_kept_as_the_provider_statement(conn, settings, env, graph, brief):
    """X-App-Usage is Meta's rate-limit header. A number the platform sent is not a number we made.

    The body's own ``quota_usage`` outranks it when both arrive, so this case takes the body's numbers
    away and shows the header is still kept — a header is not thrown out just because it is not the
    measurement the ledger would have preferred.
    """
    make_pack(settings)
    graph.limit_body = {"data": []}
    result = push(conn, settings, env=env, graph=graph)
    assert "x-app-usage" in result.quota_reported.lower()
    assert "0.02" in result.quota_reported, "the platform's own value, verbatim"
    row = store.get(conn, "instagram", brief)
    assert "x-app-usage" in json.dumps(row["detail"]).lower()


def test_the_body_says_more_than_the_header_and_wins(conn, settings, env, graph, brief):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    assert result.quota_reported == "quota_usage=1 of 100 per 86400s"


def test_a_publish_that_never_asked_still_reports_no_quota(conn, settings, env, brief):
    make_pack(settings)
    result = push(conn, settings, env={credentials.IG_USER_ENV: ACCOUNT}, graph=FakeGraph())
    assert result.state == "deferred"
    assert result.quota_reported == NOT_EXPOSED or result.quota_reported == ""


# --------------------------------------------------------------------------- credential hygiene


def test_the_token_appears_nowhere_even_when_meta_prints_it(conn, settings, env, graph, brief):
    make_pack(settings)
    graph.reject_media = graph.error(f"Invalid OAuth access token - {TOKEN} in the header")
    result = push(conn, settings, env=env, graph=graph)
    row = store.get(conn, "instagram", brief)
    blob = json.dumps(
        {
            "result": result.as_dict(),
            "row": row,
            "markdown": instagram.render_markdown(result),
            "plan": instagram.plan(settings, brief_id=brief, environ=env, conn=conn),
        },
        default=str,
    )
    assert TOKEN not in blob
    assert "<redacted>" in blob, "the scrubbing left a mark rather than a hole"
    for calls in conn.execute("SELECT detail FROM provider_calls").fetchall():
        assert TOKEN not in str(calls[0])


def test_the_bare_token_never_enters_a_url_that_the_ledger_keeps(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    row = store.get(conn, "instagram", brief)
    for entry in (result.endpoint, row["url"], row["detail"]["endpoint"]):
        assert TOKEN not in str(entry)
        assert "access_token" not in str(entry)


def test_every_call_lands_in_the_provider_ledger_at_zero_cost(conn, settings, env, graph, brief):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM provider_calls WHERE provider_id = ?", (instagram.PROVIDER_ID,)
        ).fetchall()
    ]
    assert len(rows) >= 4
    assert {float(r["cost_inr"]) for r in rows} == {0.0}
    assert {str(r["capability"]) for r in rows} == {"publish"}


# ------------------------------------------------------------------------------- what is written


def test_the_row_carries_the_pack_the_caption_and_the_container(conn, settings, env, graph, brief):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    detail = store.get(conn, "instagram", brief)["detail"]
    assert detail["pack"] == f"brf_i1/{PACK_STAMP}"
    assert detail["media_type"] == "IMAGE"
    assert detail["container_id"] == CONTAINER
    assert detail["caption"].startswith(CAPTION)
    assert detail["caption_source"] == "pack"
    assert len(detail["image_checks"]) == 2, "one probe and one read-back"
    assert detail["actor"] == "cli"


def test_the_probe_result_is_kept_with_the_address_that_answered(conn, settings, env, graph, brief):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    checks = store.get(conn, "instagram", brief)["detail"]["checks"]
    assert checks[0]["reachable"] is True
    assert checks[0]["bytes"] == CARD_BYTES
    assert checks[0]["url"] == f"{SITE}/brief/{instagram.ASSET_ROOT}/brf_i1-{PACK_STAMP}/post.jpg"


def test_a_renamed_pack_folder_is_the_pack_that_publishes(conn, settings, env, graph, brief):
    """Two packs for one brief: the owner's ``--pack`` decides, and a name that misses stays visible."""
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph, pack="brf_i1/nope")
    assert result.state == "deferred"
    assert result.pack_id == ""
    assert "no Instagram pack exists for this brief" in result.detail


def test_a_card_that_is_in_the_pack_but_not_in_the_export_is_told_apart_from_a_dead_url(
    conn, settings, env, graph, brief
):
    make_pack(settings, deployed=False)
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "deferred"
    assert "not in the export directory" in result.detail
    assert "package" in result.detail
    assert graph.seen == [], "this refusal happens before any socket"


def test_the_second_push_reports_itself_against_the_same_row(conn, settings, env, brief):
    make_pack(settings)
    first, second = FakeGraph(), FakeGraph()
    push(conn, settings, env=env, graph=first)
    second.no_permalink = True
    result = push(conn, settings, env=env, graph=second)
    row = store.get(conn, "instagram", brief)
    assert row["attempts"] == 2
    assert result.ok is True
    assert row["url"] == PERMALINK, "a failed read-back does not erase a live address"


def test_the_published_url_survives_a_later_held_attempt(conn, settings, env, graph, brief):
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    controls.pause(conn, actor="owner", reason="hold")
    push(conn, settings, env=env, graph=FakeGraph())
    assert store.get(conn, "instagram", brief)["url"] == PERMALINK


# ------------------------------------------------------------------------------- reporting


def test_markdown_reads_a_fresh_result_and_a_stored_row_the_same_way(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    result = push(conn, settings, env=env, graph=graph)
    from_result = "\n".join(instagram.render_markdown(result))
    from_row = "\n".join(instagram.render_markdown(store.get(conn, "instagram", brief)))
    assert PERMALINK in from_result and PERMALINK in from_row
    assert MEDIA in from_row
    assert "cost: 0.00 INR" in from_result
    assert "verified" in from_result
    for secret in SECRETS:
        assert secret not in from_result and secret not in from_row


def test_a_held_row_explains_what_held_it(conn, settings, env, brief):
    make_pack(settings)
    controls.pause(conn, actor="owner", reason="on leave")
    result = push(conn, settings, env=env, graph=FakeGraph())
    lines = "\n".join(instagram.render_markdown(result))
    assert "held" in lines
    assert "master pause stopped this" in lines


def test_the_next_steps_are_commands_in_the_order_the_channel_is_built(settings, env, brief, conn):
    make_pack(settings)
    values = instagram.plan(settings, brief_id=brief, environ=env, conn=conn)
    steps = instagram.setup_steps(values)
    assert any("push website" in step for step in steps)
    assert values["setup_steps"] == [] or steps == values["setup_steps"]


def test_an_unconfigured_channel_is_told_which_three_things_it_needs(settings):
    values = instagram.plan(settings, environ={})
    steps = "\n".join(instagram.setup_steps(values))
    assert credentials.IG_USER_ENV in steps
    assert credentials.IG_TOKEN_ENV in steps
    assert credentials.PUBLIC_BASE_ENV in steps
    assert "Advanced Access" in steps


# ------------------------------------------------------------- the dependency, as the panel sees it


def test_instagram_now_knows_its_publish_goes_out_with_the_site(conn, settings, env):
    """The requirement text always said so; the dependency table is where that becomes enforceable."""
    readiness = credentials.check("instagram", settings=settings, environ=env)
    assert readiness.depends_on == "website"
    assert readiness.ready is True
    assert "goes out with the website channel" in readiness.summary
    status = credentials.status_block(settings=settings, environ=env, conn=conn)
    rows = {row["platform"]: row for row in status["channels"]}
    assert rows["instagram"]["dependency_ready"] is False
    assert rows["instagram"]["can_act"] is False
    # ``manual_only`` on a readiness row means "every requirement is a person's own action". Instagram
    # has three variables to set, so it is False here — the manual *route* is the catalogue's
    # declaration, which is what ``manual_channels`` and ``can_act`` carry.
    assert rows["instagram"]["manual_only"] is False
    assert "instagram" in status["manual_channels"]
    assert instagram.automation_allowed() is False


def test_the_channel_offers_images_and_carousels_only_and_says_why(conn, settings, env, graph, brief):
    """No reels branch exists, on purpose: that API needs a publicly reachable video URL, and this
    install has none. A code path with no possible input is decoration, so the refusal is tested
    where it can actually happen — a card the deployed site does not serve as an image."""
    make_pack(settings)
    push(conn, settings, env=env, graph=graph)
    forms = graph.forms("media")
    assert forms and all("image_url" in form for form in forms)
    assert all("video_url" not in form for form in forms)
    assert "REELS" not in json.dumps([instagram.MEDIA_FIELDS, instagram.LIMIT_FIELDS])


def test_a_card_the_site_does_not_serve_as_an_image_is_refused(
    conn, settings, env, graph, brief
):
    make_pack(settings)
    graph.image_headers = {"content-type": "text/html; charset=utf-8", "content-length": "512"}
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "deferred"
    assert result.error == "the deployed card is not an image"
    assert "text/html" in result.detail
    assert graph.graph() == [], "a bad card costs no API call"
    assert store.get(conn, "instagram", brief)["attempts"] == 0


def test_a_host_that_says_nothing_about_the_type_is_not_refused_for_silence(
    conn, settings, env, graph, brief
):
    """Absence of a content-type header is not a disagreement, the way an absent caption is not."""
    make_pack(settings)
    graph.image_headers = {"content-length": str(CARD_BYTES)}
    result = push(conn, settings, env=env, graph=graph)
    assert result.state == "published"
