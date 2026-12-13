"""The promises :mod:`lexbrief.distribute.ship` makes about Phase 6's one-command answer.

``ship`` is the module that turns five adapters into one sentence, so what is tested here is not whether
a channel can send — each adapter's own suite covers that — but whether the orchestration keeps the four
rules its module docstring states:

1. **The order is a dependency.** Website first, Instagram immediately after it, because the Graph API is
   handed a URL rather than a file. LinkedIn and RSS have no send at all.
2. **The preview is an opinion, the row is the fact.** :func:`ship.decide` and :func:`ship.channels` write
   nothing, and :func:`ship.ship` still calls the adapter rather than acting on its own prediction.
3. **A refusal is not a skip.** A paused or unconfigured channel reaches its adapter so a ``held`` or
   ``deferred`` row exists; only an answer the disk already proves (a pack that was never built, a channel
   already recorded as out) is settled without asking.
4. **Bad news is per channel.** One refusal never cancels another channel's work, and one channel's
   success never gets to overwrite a fact a platform or the owner already recorded.

Plus the two things that make the layer usable rather than merely correct: every number the reports print
is a cost of 0.00 INR, and nothing in this module may open a socket unless a caller handed it a transport
that does. The tests below use a transport that raises on the single method the adapters call, so an
accidental outbound request fails the suite instead of sending it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import controls, packages, pieces, ship, store
from lexbrief.distribute.store import DistributionError
from lexbrief.storage.repo import connect
from test_distribute_carousel import FakeRender

HEADLINE = "Supreme Court hears the first AI liability case"
LEAD = "The court spent four hours on who is answerable when a model is wrong. It reserved judgment."
KEY_POINTS = [
    "The bench asked whether a developer or a deployer carries the duty of care.",
    "Two states have already filed model-credit rules this case would preempt.",
]
WHY = "Whichever way it falls, every contract that ships a model gets rewritten."
STAMP = "2026-12-12T09:00:00+00:00"
BASE = "https://mohiths-brief.pages.dev"

#: Every variable that could hand an adapter a real credential. ``Settings.from_env`` reads the process
#: environment, so a test must not inherit whatever the owner's shell happens to hold.
CREDENTIAL_VARS = (
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_PAGES_PROJECT",
    "LEXBRIEF_CF_TOKEN",
    "LEXBRIEF_CF_ACCOUNT_ID",
    "LEXBRIEF_CF_PROJECT",
    "LEXBRIEF_PAGES_COMMAND",
    "LEXBRIEF_DEPLOY_COMMAND",
    "LEXBRIEF_DEPLOY_MODE",
    "LEXBRIEF_IG_USER_ID",
    "LEXBRIEF_IG_ACCESS_TOKEN",
    "LEXBRIEF_YT_CREDENTIALS",
    "LEXBRIEF_YT_PACK",
    "LEXBRIEF_YT_VIDEO",
)


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    for name in CREDENTIAL_VARS:
        monkeypatch.delenv(name, raising=False)
    return Settings.from_env()


@pytest.fixture()
def env():
    """An origin and nothing else: the cheapest state in which a plan is worth printing."""
    return {"LEXBRIEF_PUBLIC_BASE_URL": BASE}


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def add_brief(conn, brief_id, *, review_status="approved", publish_status="published"):
    """A stored brief in the state a ship run is allowed to act on."""
    event = f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-12', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead, body,"
        " why_it_matters, key_points_json, caveats_json, source_count, review_status,"
        " publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, ?, 'Body.', ?, ?, '[]', 3, ?,"
        " ?, ?, 588, ?, ?)",
        (
            brief_id,
            event,
            HEADLINE,
            LEAD,
            WHY,
            json.dumps(KEY_POINTS),
            review_status,
            publish_status,
            STAMP,
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


@pytest.fixture()
def brief(conn):
    return add_brief(conn, "brf_ship01")


class RecordingRunner:
    """The deploy seam, used only to prove what was and was not asked for."""

    def __init__(self, *, code=0, output="ok"):
        self.code = code
        self.output = output
        self.calls: list[str] = []

    def __call__(self, command, cwd, timeout):
        self.calls.append(str(command))
        return self.code, self.output


class ExplodingTransport:
    """No outbound request is expected anywhere in this file, so one is a test failure."""

    def __init__(self):
        self.calls: list[str] = []

    def request(self, *args, **kwargs):
        self.calls.append(str(args[:2]))
        raise AssertionError("ship must not reach the network without being told to")


def entry_for(report, platform):
    for entry in report["results"]:
        if entry["platform"] == platform:
            return entry
    raise AssertionError(
        f"{platform} is missing from the ship report: "
        f"{[entry['platform'] for entry in report['results']]}"
    )


# ------------------------------------------------------------------------------ the shape of the run


def test_the_order_is_the_dependency_and_the_actions_are_the_honest_ones():
    """Website before Instagram because the card has to be public; LinkedIn never, because it cannot be."""
    assert ship.ORDER == ("website", "instagram", "youtube", "linkedin", "rss")
    assert ship.ORDER.index("website") < ship.ORDER.index("instagram")
    assert set(ship.PUSH) == {"website", "instagram", "youtube"}
    assert ship.ACTION["linkedin"] == "package"
    assert ship.ACTION["rss"] == "measure"
    assert ship.pushable("linkedin") is False
    assert ship.pushable("website") is True


def test_only_the_catalogue_decides_what_may_run_unattended():
    """``automation_allowed`` asks the adapter that owns the route, so the plan cannot drift from it."""
    assert ship.automation_allowed("website") is True
    assert ship.automation_allowed("youtube") is True
    assert ship.automation_allowed("instagram") is False, "Advanced Access is the owner's approval"
    assert ship.automation_allowed("linkedin") is False
    assert ship.automation_allowed("rss") is False


def test_an_unapproved_brief_is_not_shipped(conn, settings, env):
    """The ladder runs for a brief the owner has approved, and the refusal is a usage problem."""
    add_brief(conn, "brf_draft01", review_status="pending", publish_status="pending")
    with pytest.raises(DistributionError) as excinfo:
        ship.ship(conn, settings, brief_id="brf_draft01", environ=env)
    assert excinfo.value.kind == "not_approved"
    assert store.counts(conn)["total"] == 0, "a refused ship must not have written a row on the way out"


# ---------------------------------------------------------------------------- the preview writes nothing


def test_decide_and_the_plan_and_the_view_are_reads(conn, settings, brief, env):
    """Three read-only entry points, and the ledger has to be as empty afterwards as it was before."""
    for name in ship.ORDER:
        ship.decide(conn, settings, platform=name, brief_id=brief, environ=env)
    ship.channels(conn, settings, brief_id=brief, environ=env)
    ship.overview(conn, settings, brief_id=brief, environ=env)
    assert store.counts(conn)["total"] == 0
    assert store.list_rows(conn) == []
    assert not list(Path(settings.data_root / "social").glob("**/carousel.pdf")), (
        "a plan is not a build; drawing a deck is eight renderer launches somebody did not ask for"
    )


def test_the_plan_separates_the_files_from_the_send(conn, settings, brief, env):
    """A paused channel still gets its package: two decisions, and the pause only owns one of them."""
    controls.pause(conn, actor="owner", reason="holiday")
    deck = ship.decide(conn, settings, platform="linkedin", brief_id=brief, environ=env)
    assert deck["local"] == "build", "the pause stops bytes leaving, not files being made"
    assert deck["send"] == "none" and deck["reaches"] is False
    site = ship.decide(conn, settings, platform="website", brief_id=brief, environ=env)
    assert site["kind"] == "paused"
    assert site["refusal"] == "held"
    assert site["send"] == "reach", "a held row is the ledger telling the truth about tonight"


def test_a_channel_the_disk_has_already_answered_is_not_asked(settings, conn, brief):
    """YouTube configured but with no video is a fact about the filesystem, so no consent is burned."""
    admin = settings.admin_root
    admin.mkdir(parents=True, exist_ok=True)
    client = admin / "client_secret.json"
    client.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "lexbrief.apps.googleusercontent.com",
                    "client_secret": "secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            }
        ),
        encoding="utf-8",
    )
    (admin / "youtube_oauth.json").write_text(
        json.dumps(
            {
                "refresh_token": "rt",
                "client_id": "lexbrief.apps.googleusercontent.com",
                "client_secret": "secret",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            }
        ),
        encoding="utf-8",
    )
    environ = {"LEXBRIEF_PUBLIC_BASE_URL": BASE, "LEXBRIEF_YT_CREDENTIALS": str(client)}
    answer = ship.decide(conn, settings, platform="youtube", brief_id=brief, environ=environ)
    assert answer["ready"] is True, "the credentials are configured, which is not the same as a file to send"
    assert answer["kind"] == "no_package"
    assert answer["reaches"] is False and answer["send"] == "skip"
    assert "made by" in answer["why"], "the refusal names the action that produces the missing file"
    ship.channels(conn, settings, brief_id=brief, environ=environ)
    assert store.counts(conn)["total"] == 0


def test_the_dependency_follows_the_run_not_the_calendar(conn, settings, brief, env):
    """Instagram rides the website upload: met inside a run that sent it, unknown when nobody asked."""
    ig = lambda **kw: ship.decide(  # noqa: E731 - a one-line probe keeps the three cases side by side
        conn,
        settings,
        platform="instagram",
        brief_id=brief,
        environ={**env, "LEXBRIEF_IG_USER_ID": "1784", "LEXBRIEF_IG_ACCESS_TOKEN": "EAAb"},
        **kw,
    )
    assert ig(done=["website"])["dependency"] == "met"
    asked = ig(asked=["website", "instagram"])
    assert asked["dependency"] == "unmet"
    assert asked["kind"] == "waiting_on_dependency"
    assert asked["reaches"] is False, "the card is not public yet, so a container would name an empty URL"
    lone = ig()
    assert lone["dependency"] == "unknown"
    assert lone["reaches"] is True, "the adapter fetches the URL; that answer beats a guess from a laptop"


def test_a_row_the_platform_answered_for_is_not_asked_again(conn, settings, brief, env):
    """``already_out`` is the one skip that comes from the ledger rather than the disk."""
    store.record(conn, platform="website", brief_id=brief, state="published", url=f"{BASE}/x.md")
    answer = ship.decide(conn, settings, platform="website", brief_id=brief, environ=env)
    assert answer["kind"] == "already_out" and answer["reaches"] is False
    forced = ship.decide(conn, settings, platform="website", brief_id=brief, environ=env, force=True)
    assert forced["kind"] != "already_out", "--force means the owner wants it sent again"


# ----------------------------------------------------------------------------------------- the ship


def test_ship_files_the_refusals_and_reaches_no_socket(conn, settings, brief, env):
    """The whole ladder on a machine with no credentials: rows for what was asked, none for what wasn't."""
    boom = ExplodingTransport()
    runner = RecordingRunner()
    report = ship.ship(
        conn,
        settings,
        brief_id=brief,
        actor="owner",
        environ=env,
        transport=boom,
        runner=runner,
        render_svg=FakeRender(),
    )
    assert boom.calls == [] and runner.calls == []
    assert [entry["platform"] for entry in report["results"]] == list(ship.ORDER)
    by_platform = {entry["platform"]: entry for entry in report["results"]}

    assert by_platform["website"]["reached"] is True
    assert by_platform["website"]["state"] == "deferred"
    assert by_platform["instagram"]["state"] == "deferred", "no pack on disk is the adapter's own answer"
    assert by_platform["youtube"]["reached"] is True
    assert by_platform["youtube"]["state"] == "deferred", "no consent is the platform's answer"
    assert by_platform["linkedin"]["state"] == "package_ready"
    assert by_platform["linkedin"]["ok"] is True and by_platform["linkedin"]["reached"] is False
    assert by_platform["rss"]["state"] in {"package_ready", "deferred"}
    assert report["skipped"] == [], "every channel was described, and none was passed over unasked"

    assert report["out"] == [], "nothing left this machine, and the report may not say otherwise"
    assert report["failed"] == []
    assert "sent nothing" in report["summary"]
    rows = {row["platform"]: row for row in store.for_brief(conn, brief)}
    needed = {"website", "instagram", "linkedin"}
    assert set(rows) >= needed, "a refusal with no row is a refusal nobody sees"
    assert all(row["cost_inr"] == 0 for row in rows.values())
    assert report["cost_inr"] == 0


def test_a_built_deck_replaces_the_preview_that_said_it_was_missing(conn, settings, brief, env):
    """The sentence must follow the state: package_ready beside "missing carousel.pdf" is a contradiction."""
    report = ship.ship(
        conn, settings, brief_id=brief, actor="owner", environ=env,
        transport=ExplodingTransport(), render_svg=FakeRender(),
    )
    deck = entry_for(report, "linkedin")
    assert deck["state"] == "package_ready"
    assert "missing carousel.pdf" not in deck["detail"]
    assert "file(s)" in deck["detail"]
    files = sorted(p.name for p in Path(deck["package"]["directory"]).iterdir())
    assert {"carousel.pdf", "slides.json", "alt.txt"} <= set(files)
    row = store.get(conn, "linkedin", brief)
    assert row["state"] == "package_ready" and row["verified"], "a PDF that parses is a measured fact"


def test_the_pause_holds_the_send_and_still_builds_the_files(conn, settings, brief, env):
    """Rule three under the pause: the adapter is reached, files are made, and the row says ``held``.

    Instagram is the one that does not say ``held``, and it is the exception an owner wants. Its *local*
    half — build the deck, stage the card — is not stopped by the pause, and it refuses first for want of
    a pack to choose from, so the row names the blocker the owner can actually act on instead of a hold
    that would silently disappear the moment they resumed. A pause must not hide a worse truth.
    """
    controls.pause(conn, actor="owner", reason="nothing tonight")
    report = ship.ship(
        conn, settings, brief_id=brief, actor="owner", environ=env,
        transport=ExplodingTransport(), render_svg=FakeRender(),
    )
    assert report["paused"] is True
    assert report["out"] == []
    held = {name: store.get(conn, name, brief)["state"] for name in ("website", "youtube")}
    assert held == {"website": "held", "youtube": "held"}
    assert sorted(report["held"]) == ["website", "youtube"]
    gram = store.get(conn, "instagram", brief)
    assert gram["state"] == "deferred"
    assert "no card to stage" in gram["error"], (
        "the row names the blocker the owner can act on, not merely that someone paused"
    )
    assert "pause" not in gram["error"]
    assert entry_for(report, "linkedin")["state"] == "package_ready"
    assert report["summary"].count("master pause") == 1


def test_a_schedule_may_not_press_a_channel_the_owner_never_opted_in(conn, settings, brief, env):
    """``automatic=True`` narrows the run; the opt-in and the catalogue both have to agree."""
    site = ship.decide(conn, settings, platform="website", brief_id=brief, environ=env, automatic=True)
    assert site["kind"] == "not_opted_in"
    assert site["send"] == "reach", "the channel is asked so the row records the deferral itself"
    assert "auto --platform website" in site["why"]

    controls.set_automatic(
        conn, "instagram", enabled=True, actor="owner", confirm=True, reason="trust the checks"
    )
    gram = ship.decide(
        conn, settings, platform="instagram", brief_id=brief, automatic=True,
        environ={**env, "LEXBRIEF_IG_USER_ID": "1784", "LEXBRIEF_IG_ACCESS_TOKEN": "EAAb"},
    )
    assert gram["opted_in"] is True
    assert gram["kind"] == "manual_route", "an opt-in cannot overrule what the catalogue declares"
    assert "push instagram" in gram["why"], "the refusal still tells the owner the press that does work"


def test_the_run_reports_an_already_out_channel_without_touching_it(conn, settings, brief, env):
    """The one downgrade this build must never make: a live post rewritten as a to-do."""
    ship.mark_posted(conn, settings, platform="youtube", brief_id=brief,
                     url="https://youtube.com/watch?v=shown", actor="owner")
    before = store.get(conn, "youtube", brief)
    assert before["state"] == "marked_posted" and before["attempts"] == 0

    report = ship.ship(
        conn, settings, brief_id=brief, actor="owner", environ=env,
        transport=ExplodingTransport(), render_svg=FakeRender(),
    )
    after = store.get(conn, "youtube", brief)
    gram = entry_for(report, "youtube")
    assert gram["state"] == "marked_posted"
    assert gram["ok"] is True and gram["reached"] is False
    assert after["state"] == "marked_posted", "a folder measurement may not demote a post that exists"
    assert after["attempts"] == before["attempts"]
    assert after["url"] == "https://youtube.com/watch?v=shown"
    assert "youtube" in report["ready"], "ready means ready to look at, and the row says it is out"


def test_one_channel_s_breakage_does_not_cancel_another_s(conn, settings, brief, env):
    """A failed website deploy makes Instagram pointless, not the whole run."""
    store.record(conn, platform="website", brief_id=brief, state="failed", error="the command exited 1")
    report = ship.ship(
        conn, settings, brief_id=brief, actor="owner", environ=env,
        transport=ExplodingTransport(), render_svg=FakeRender(),
    )
    assert entry_for(report, "linkedin")["ok"] is True, "the deck never needed the website"
    assert entry_for(report, "rss")["state"] in {"package_ready", "deferred"}
    assert store.get(conn, "linkedin", brief)["state"] == "package_ready"


def test_a_limited_run_leaves_the_other_channels_alone(conn, settings, brief, env):
    """``push --platform`` is the whole point of the verb: only the named channel is even described."""
    report = ship.ship(
        conn, settings, brief_id=brief, platforms=("linkedin",), actor="owner", environ=env,
        transport=ExplodingTransport(), render_svg=FakeRender(),
    )
    assert [entry["platform"] for entry in report["results"]] == ["linkedin"]
    assert report["order"] == ["linkedin"]
    assert store.counts(conn)["total"] == 1
    with pytest.raises(DistributionError) as excinfo:
        ship.ship(conn, settings, brief_id=brief, platforms=("myspace",))
    assert excinfo.value.kind == "unknown_platform"


# ---------------------------------------------------------------------------- the owner's own word


def test_marking_a_channel_posted_records_a_person_not_a_read_back(conn, settings, brief, env):
    """``marked_posted`` and ``published`` are different claims, and the flag has to keep them apart."""
    ship.ship(conn, settings, brief_id=brief, actor="owner", environ=env,
              transport=ExplodingTransport(), render_svg=FakeRender())
    result = ship.mark_posted(conn, settings, platform="linkedin", brief_id=brief,
                              url="https://linkedin.com/feed/update/1", actor="owner", note="posted")
    assert result["ok"] is True and result["previous"] == "package_ready"
    row = store.get(conn, "linkedin", brief)
    assert row["state"] == "marked_posted"
    assert row["verified"] == 0, "the owner's word is the state, not a fact this build measured"
    assert row["attempts"] == 1, "the deck build was an attempt; the mark itself is not one"
    assert row["url"] == "https://linkedin.com/feed/update/1"
    assert row["published_at"], "an untimestamped post would make the monthly count say nothing went out"

    again = ship.mark_posted(conn, settings, platform="linkedin", brief_id=brief, actor="owner")
    assert again["url"] == "https://linkedin.com/feed/update/1", "no URL given keeps the one on the row"
    assert store.get(conn, "linkedin", brief)["state"] == "marked_posted"


def test_marking_does_not_quietly_replace_what_a_platform_reported(conn, settings, brief, env):
    """The platform's answer outranks a person's memory until the owner says they know better."""
    store.record(conn, platform="rss", brief_id=brief, state="published", url=f"{BASE}/feed.xml")
    with pytest.raises(DistributionError) as excinfo:
        ship.mark_posted(conn, settings, platform="rss", brief_id=brief, actor="owner")
    assert excinfo.value.kind == "already_published"
    assert "--force" in str(excinfo.value)
    assert store.get(conn, "rss", brief)["state"] == "published"
    forced = ship.mark_posted(conn, settings, platform="rss", brief_id=brief, actor="owner", force=True)
    assert forced["state"] == "marked_posted"


def test_marking_needs_who_did_it(conn, settings, brief):
    with pytest.raises(DistributionError) as excinfo:
        ship.mark_posted(conn, settings, platform="linkedin", brief_id=brief, actor="  ")
    assert excinfo.value.kind == "missing_actor"


# --------------------------------------------------------------------------- the approve/reject hooks


def test_the_deploy_that_already_ran_gets_a_row_and_a_skip_stays_a_skip(conn, settings, brief):
    """``approve --no-deploy`` is not a publish, and the ledger is where that distinction has to live."""
    for mode, expected in (("none", "planned"), ("skipped", "planned"), ("cloudflare", "published")):
        row = ship.website_row_from_deploy(
            conn, settings, brief, mode=mode, ok=(mode == "cloudflare"), actor="publisher"
        )["row"]
        assert row["state"] == expected, f"mode={mode}"
    assert store.get(conn, "website", brief)["verified"] == 0, "a command that exited 0 is not a read-back"


def test_after_approval_survives_a_broken_world(conn, settings, brief, env, monkeypatch):
    """The brief is published before the hook runs, so the hook may report a failure but never raise."""
    def broken(*args, **kwargs):
        raise RuntimeError("the deck would not assemble")

    monkeypatch.setattr(ship, "ensure_packages", broken)
    logged: list[tuple[str, str]] = []
    report = ship.after_approval(
        settings, conn, brief, actor="cli", deck=False, environ=env,
        log=lambda action, detail: logged.append((action, detail)),
    )
    assert report["status"] == "hook_failed"
    assert "RuntimeError" in report["error"]
    assert report["cost_inr"] == 0
    assert logged and logged[0][0] == "ship", "the approval log has to carry the hook's own sentence"


def test_after_approval_records_the_deploy_and_makes_the_packages(conn, settings, brief, env):
    """The local half only: files on disk, a website row that says nothing was uploaded, no socket."""
    boom = ExplodingTransport()
    report = ship.after_approval(
        settings, conn, brief, actor="cli", deck=True, environ=env, ship_opted_in=False,
        deploy={"mode": "none", "ok": True, "seconds": 0.4},
    )
    assert report["status"] == "ok"
    assert report["ship"] is None, "an approval with nothing opted in does not silently start a send"
    assert report["website"]["state"] == "planned"
    ready = {entry["platform"] for entry in report["packages"]["channels"] if entry["complete"]}
    assert "linkedin" in ready
    assert boom.calls == []


def test_after_rejection_leaves_no_row_pointing_at_a_deleted_brief(conn, settings, brief, env):
    ship.ship(conn, settings, brief_id=brief, actor="owner", environ=env,
              transport=ExplodingTransport(), render_svg=FakeRender())
    assert store.counts(conn)["total"] > 0
    result = ship.after_rejection(settings, conn, brief, actor="owner", reason="wrong facts")
    assert result["status"] == "ok"
    assert set(result["removed_rows"]) >= {"website", "linkedin"}
    assert store.counts(conn)["total"] == 0


# ------------------------------------------------------------------------------------ what it prints


def test_the_reports_never_print_a_python_object(conn, settings, brief, env):
    """Four payloads, four templates: a leaked dict in a report is the bug this guards."""
    payloads = [
        ship.channels(conn, settings, brief_id=brief, environ=env),
        ship.overview(conn, settings, brief_id=brief, environ=env),
        ship.ensure_packages(conn, settings, brief_id=brief, actor="owner", environ=env,
                             render_svg=FakeRender()),
        ship.ship(conn, settings, brief_id=brief, actor="owner", environ=env,
                  transport=ExplodingTransport(), render_svg=FakeRender()),
    ]
    for payload in payloads:
        lines = ship.render_markdown(payload)
        assert lines, "an empty report reads as a bug rather than as an answer"
        joined = "\n".join(lines)
        assert "brief_id':" not in joined and "{'" not in joined, lines[:4]
        assert "cost: 0.00 INR" in joined
    assert ship.render_markdown({}) == ["nothing to report"]


def test_detail_sentences_are_said_once(conn, settings, brief, env):
    """The preview and the adapter raise the same sentence; the entry may only print it once."""
    controls.pause(conn, actor="owner", reason="holiday, nothing goes out")
    entry = ship._step(  # noqa: SLF001 - the doubling this guards lives inside this function
        conn,
        settings,
        ship.decide(conn, settings, platform="website", brief_id=brief, environ=env),
        piece=pieces.load(conn, brief),
        measured=packages.contents(settings, "website", brief_id=brief, conn=conn, environ=env),
        actor="owner", automatic=False, environ=env, url="", pack="", video="", force=False,
        deck=False, runner=RecordingRunner(), transport=ExplodingTransport(), sender=None,
        token_provider=None, render_svg=None, at="",
    )
    pause_line = "the master pause is on"
    assert entry["state"] == "held"
    assert entry["detail"].count(pause_line) == 1, entry["detail"]
    assert "measured on disk" not in entry["detail"], (
        "a channel that is being asked is not the one a folder measurement should be describing"
    )


def test_follow_up_names_the_command_that_changes_the_answer(conn, settings, brief, env):
    """Every line is a step an owner can take, and the channel's name is said once per line."""
    controls.pause(conn, actor="owner", reason="hold everything")
    report = ship.ship(conn, settings, brief_id=brief, actor="owner", environ=env,
                       transport=ExplodingTransport(), render_svg=FakeRender())
    steps = report["next"]
    assert steps, "a refusal without a next step is the kind of error message that ends an evening"
    joined = "\n".join(steps)
    assert "scripts\\distribute.cmd resume" in joined, "the pause is the first thing standing in the way"
    assert steps[-1].startswith("Re-ask any time with: scripts\\distribute.cmd plan --brief")
    for line in steps:
        for name in ship.ORDER:
            assert not line.startswith(f"{name}: {name}:"), line
        assert "  " not in line.strip(), f"collapsed text should not come back: {line!r}"
    assert joined.count("hold everything") == len([s for s in steps if "hold everything" in s])


def test_the_summary_keeps_sent_and_ready_apart(conn, settings, brief, env):
    """"A platform answered" and "a folder is finished" are different claims about different things."""
    report = ship.ship(conn, settings, brief_id=brief, actor="owner", environ=env,
                       transport=ExplodingTransport(), render_svg=FakeRender())
    summary = report["summary"]
    assert summary.startswith("sent nothing on request for brf_ship01")
    assert "ready to post by hand: linkedin" in summary
    assert "waiting:" in summary
    assert json.dumps(report, default=str).count('"cost_inr": 0.0') > 1
