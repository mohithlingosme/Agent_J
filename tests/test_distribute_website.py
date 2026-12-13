"""Tests for :mod:`lexbrief.distribute.pieces` and :mod:`lexbrief.distribute.website`.

The website channel is the one that can most easily lie, because a deploy command that exits 0 looks
identical to a deploy that published anything. These tests hold it to the ladder in its docstring:

1. **The URL a channel verifies is the file the exporter wrote.** ``export_name`` comes from the same
   helper the RSS feed and ``publishing.export_published`` use, which needs ``events.event_date`` —
   so that join is asserted against the helper directly, not against a constant someone copied.
2. **Only an approved piece leaves the machine**, and approval is read from the column that actually
   holds it (``review_status``), with the already-published row as the second honest door. A brief
   whose generation failed cannot ship however the owner marked it.
3. **A plan touches nothing**: no row, no provider call, no subprocess, no credential value.
4. **A deploy is not a publish until the site says so**, and "the site says so" means the headline is
   in the body — a 200 from a soft-error page is not proof.
5. **One push is one attempt**, whichever way it ended.
6. **The tool's own words are kept, minus any credential in them**, and the row's live URL survives a
   later failure or pause, because an old page staying up is not this push's business.
7. **Nothing can cost anything**: every ledger row this path writes carries cost 0.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.deploy import exports_directory
from lexbrief.distribute import controls, credentials, http, pieces, store, website
from lexbrief.pipeline_cli import _brief_filename
from lexbrief.providers.catalogue import NOT_EXPOSED
from lexbrief.providers.registry import ProviderRegistry
from lexbrief.storage.repo import connect

HEADLINE = "Supreme Court hears the first AI liability case"
CF_TOKEN = "cft_9931zz_long_cloudflare_api_token_value"
CF_ACCOUNT = "acct_4412_zero_one_two"
SITE = "https://mohiths-brief.pages.dev"
STAMP = "2026-12-12T09:00:00+00:00"

CONFIGURED = {
    "LEXBRIEF_DEPLOY_MODE": "cloudflare",
    "CLOUDFLARE_API_TOKEN": CF_TOKEN,
    "CLOUDFLARE_ACCOUNT_ID": CF_ACCOUNT,
    "LEXBRIEF_PUBLIC_BASE_URL": SITE,
}


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    """An empty v5 database with the catalogue synced, so ``provider_calls`` has rows to join."""
    connection = connect(":memory:")
    ProviderRegistry(connection).sync()
    yield connection
    connection.close()


@pytest.fixture()
def wrangler(monkeypatch):
    """Pretend the vendor's CLI is installed. Whether the laptop has it is not a test input."""
    monkeypatch.setattr(
        credentials, "_which", lambda name: f"C:\\node\\{name}.cmd" if name == "wrangler" else ""
    )


def add_brief(
    conn,
    brief_id: str,
    *,
    event_id: str = "",
    event_date: str = "2026-12-12",
    status: str = "ok",
    review: str = "approved",
    publish: str = "pending",
    headline: str = HEADLINE,
    word_count: int = 588,
) -> str:
    event = event_id or f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', ?, ?, ?)",
        (event, event_date, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, body,"
        " review_status, publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            brief_id,
            event,
            status,
            headline,
            "Body text.",
            review,
            publish,
            STAMP if publish == "published" else "",
            word_count,
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


def write_export(settings, piece, *, body: str = "") -> Path:
    folder = exports_directory(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / piece.export_name
    path.write_text(body or f"# {piece.title}\n\nBody.\n", encoding="utf-8")
    return path


def make_runner(exit_code: int = 0, output: str = "Published 1 file"):
    calls: list[dict] = []

    def run(command: str, cwd: Path, timeout: float):
        calls.append({"command": command, "cwd": str(cwd), "timeout": timeout})
        return exit_code, output

    return run, calls


def make_carrier(conn=None, *, status: int = 200, body: str = ""):
    """A transport whose answers stand in for the deployed site."""
    payload = (body or "").encode("utf-8")

    def opener(url, method, body_bytes, headers, timeout):
        return status, {"content-type": "text/html; charset=utf-8"}, payload

    return http.Transport(
        provider_id="website-deploy",
        capability="publish",
        conn=conn,
        opener=opener,
    )


def calls(conn, provider_id: str = "website-deploy"):
    return [
        dict(row)
        for row in conn.execute(
            "SELECT status, cost_inr, detail FROM provider_calls WHERE provider_id = ?",
            (provider_id,),
        )
    ]


# ------------------------------------------------------------------ 1 and 2: the piece and its gate


def test_the_export_name_is_the_name_the_exporter_writes(conn):
    """The whole URL promise rests on this equality, so it is asserted against the helper itself."""
    add_brief(conn, "brf_1")
    piece = pieces.load(conn, "brf_1")
    live = dict(
        conn.execute(
            "SELECT b.*, e.event_date FROM briefs b JOIN events e ON e.event_id = b.event_id"
            " WHERE b.brief_id = 'brf_1'"
        ).fetchone()
    )
    assert piece.export_name == _brief_filename(live)
    assert piece.export_name.startswith("2026-12-12-")
    assert piece.export_name.endswith("brf_1.md")


def test_a_brief_without_its_event_row_still_gets_a_date_from_created_at(conn):
    """``_brief_day`` falls back to ``created_at``; the join must not turn that into ``undated-``."""
    add_brief(conn, "brf_orphan", event_date="")
    piece = pieces.load(conn, "brf_orphan")
    assert piece.export_name.startswith("2026-12-12-"), piece.export_name


def test_the_two_directory_helpers_point_at_the_same_folder(conn, settings):
    add_brief(conn, "brf_1")
    piece = pieces.load(conn, "brf_1")
    assert piece.export_file(settings).parent == exports_directory(settings)
    assert piece.export_file(settings).name == piece.export_name


def test_a_brief_that_is_not_there_cannot_be_shipped(conn):
    with pytest.raises(store.DistributionError) as raised:
        pieces.load(conn, "brf_ghost")
    assert raised.value.kind == "missing_brief"
    assert "not in this database" in str(raised.value)
    with pytest.raises(store.DistributionError) as blank:
        pieces.load(conn, "   ")
    assert blank.value.kind == "missing_brief"


def test_an_unapproved_draft_is_refused_by_name_and_state(conn):
    add_brief(conn, "brf_d", review="draft", publish="pending", headline="Draft thing")
    with pytest.raises(store.DistributionError) as raised:
        pieces.load(conn, "brf_d")
    assert raised.value.kind == "not_approved"
    message = str(raised.value)
    assert "ok / review draft / publish pending" in message


def test_approval_of_a_failed_brief_still_cannot_ship(conn):
    """The gate is ``status == "ok"`` *and* a human decision — one of the two is not enough."""
    add_brief(conn, "brf_e", status="error", review="approved")
    with pytest.raises(store.DistributionError) as raised:
        pieces.load(conn, "brf_e")
    assert raised.value.kind == "not_approved"
    assert "error / review approved" in str(raised.value)


def test_a_published_row_is_the_second_honest_door(conn):
    """There is no ``approved`` value in ``publish_status``; the legacy path is honoured anyway."""
    add_brief(conn, "brf_p", review="draft", publish="published")
    piece = pieces.load(conn, "brf_p")
    assert piece.shipable is True
    assert piece.publish_status == "published"


def test_the_gate_can_be_asked_to_describe_rather_than_decide(conn):
    add_brief(conn, "brf_d", review="draft")
    piece = pieces.load(conn, "brf_d", require_shippable=False)
    assert piece.shipable is False
    assert piece.export_name  # naming is still useful for a report about why nothing shipped


def test_the_title_is_the_headline_collapsed_not_invented(conn):
    add_brief(conn, "brf_t", headline="  A ruling\n  on   liability,   today  ")
    assert pieces.load(conn, "brf_t").title == "A ruling on liability, today"


def test_a_target_url_needs_an_origin_and_quotes_the_file():
    piece = pieces.from_mapping(
        {"brief_id": "b1", "headline": "x", "export_name": "2026-12-12-a & b-b1.md"}
    )
    assert piece.target_url("") == ""
    assert piece.target_url(f"{SITE}/") == f"{SITE}/brief/2026-12-12-a%20%26%20b-b1.md"
    assert piece.target_url(SITE).startswith(SITE + "/brief/")
    assert pieces.from_mapping({}).export_name == ""
    assert pieces.from_mapping({}).target_url(SITE) == "", "no piece, no URL"


def test_from_mapping_keeps_a_stored_name_or_recomputes_one(conn):
    add_brief(conn, "brf_r")
    piece = pieces.load(conn, "brf_r")
    assert pieces.from_mapping(piece.as_dict()).export_name == piece.export_name
    row = dict(
        conn.execute(
            "SELECT b.*, e.event_date FROM briefs b JOIN events e ON e.event_id = b.event_id"
            " WHERE b.brief_id = 'brf_r'"
        ).fetchone()
    )
    assert pieces.from_mapping(row).export_name == _brief_filename(row)
    assert pieces.from_mapping({}).brief_id == ""


def test_describe_answers_the_only_two_questions_about_a_file(conn, settings):
    add_brief(conn, "brf_1")
    piece = pieces.load(conn, "brf_1")
    bare = pieces.describe(piece)
    assert bare["shipable"] is True
    assert "export_path" not in bare, "without a data root there is no honest file answer to give"
    write_export(settings, piece, body="x" * 512)
    full = pieces.describe(piece, settings=settings)
    assert full["export_present"] is True and full["export_bytes"] == 512
    Path(full["export_path"]).unlink()
    gone = pieces.describe(piece, settings=settings)
    assert gone["export_present"] is False and gone["export_bytes"] == 0


# ------------------------------------------------------------------------------- 3: planning


def test_inventory_measures_the_directory_or_says_it_is_absent(settings):
    empty = website.inventory(settings)
    assert empty["exists"] is False and empty["files"] == 0 and empty["bytes"] == 0
    folder = exports_directory(settings)
    folder.mkdir(parents=True)
    (folder / "a.md").write_text("1234", encoding="utf-8")
    (folder / "sub").mkdir()
    (folder / "sub" / "b.md").write_text("12345", encoding="utf-8")
    counted = website.inventory(settings)
    assert counted["exists"] is True and counted["files"] == 2 and counted["bytes"] == 9
    assert counted["directory"] == str(folder)


def test_the_environment_decides_the_mode_exactly_as_deploy_does(settings):
    assert website.selected_mode(settings, {}) == (settings.deploy_mode or "none")
    assert website.selected_mode(settings, {"LEXBRIEF_DEPLOY_MODE": " Cloudflare "}) == "cloudflare"


def test_no_mode_resolves_to_no_route_and_no_command(settings):
    assert website.command_for(settings, mode="none") == ("none", "")


def test_cloudflare_uses_the_documented_command_over_the_export_directory(settings, wrangler):
    route, command = website.command_for(settings, mode="cloudflare", brief_id="brf_1")
    assert route == "cloudflare"
    assert command.startswith("wrangler pages deploy")
    assert f'"{exports_directory(settings)}"' in command


def test_cloudflare_without_the_vendor_tool_resolves_to_nothing(settings, monkeypatch):
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    assert website.command_for(settings, mode="cloudflare") == ("cloudflare", "")


def test_an_unknown_mode_is_a_finding_not_a_crash(settings):
    """``resolve_command`` raises for a mode nobody declared; a publish path must report instead."""
    assert website.command_for(settings, mode="s3") == ("s3", "")


def test_the_pre_existing_git_route_is_untouched_by_this_module(settings):
    route, command = website.command_for(settings, mode="git", brief_id="brf_9")
    assert route == "git" and "git push" in command and "brf_9" in command


def test_a_plan_reads_the_site_back_into_the_ledger_nothing(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    piece = pieces.load(conn, "brf_1")
    write_export(settings, piece)
    planned = website.plan(settings, brief_id="brf_1", environ=CONFIGURED)
    assert planned["ready"] is True and planned["route"] == "cloudflare"
    assert planned["export"]["files"] == 1
    assert planned["public_base"] == SITE
    assert planned["cost_inr"] == 0.0
    assert store.get(conn, "website", "brf_1") is None
    assert calls(conn) == []
    assert CF_TOKEN not in json.dumps(planned, default=str)


def test_a_plan_of_an_unconfigured_channel_carries_the_steps(conn, settings, monkeypatch):
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    planned = website.plan(settings, brief_id="brf_x", environ={})
    assert planned["ready"] is False
    assert planned["route"] in ("none", "")
    assert planned["setup_steps"], "a plan that only says 'no' is not actionable"
    assert any("LEXBRIEF_DEPLOY_MODE" in step for step in planned["setup_steps"])
    assert planned["summary"].startswith("not configured:")


def test_the_declared_route_is_still_automatic():
    assert website.automation_allowed() is True


# ------------------------------------------------------------------------------- verify alone


def test_verify_without_a_url_reports_that_there_is_nothing_to_check():
    answer = website.verify(None, "")
    assert answer == {"checked": False, "verified": False, "detail": "no URL to read back"}


def test_a_headline_read_back_from_the_site_is_the_only_proof(conn):
    carrier = make_carrier(conn, status=200, body=f"<h1>{HEADLINE}</h1> and more")
    answer = website.verify(conn, f"{SITE}/brief/x.md", expect=HEADLINE, transport=carrier)
    assert answer["verified"] is True and answer["checked"] is True
    assert answer["bytes"] > 0
    assert "headline present" in answer["detail"]


def test_matching_ignores_the_layout_of_the_page(conn):
    carrier = make_carrier(conn, status=200, body=f"<h1>SUPREME\n   COURT   hears</h1>")
    answer = website.verify(conn, f"{SITE}/b.md", expect="supreme court  hears", transport=carrier)
    assert answer["verified"] is True


def test_a_soft_error_page_that_answers_200_is_not_claimed_as_verified(conn):
    carrier = make_carrier(conn, status=200, body="<h1>Something went wrong</h1>")
    answer = website.verify(conn, f"{SITE}/b.md", expect=HEADLINE, transport=carrier)
    assert answer["verified"] is False and answer["status"] == 200
    assert "does not contain the headline" in answer["detail"]


def test_a_missing_page_keeps_the_sites_own_words(conn):
    carrier = make_carrier(conn, status=404, body="no such route")
    answer = website.verify(conn, f"{SITE}/b.md", expect=HEADLINE, transport=carrier)
    assert answer["verified"] is False and answer["status"] == 404
    assert "no such route" in answer["detail"]


def test_verify_will_not_ask_a_host_it_is_not_allowed_to_reach(conn):
    answer = website.verify(conn, "https://example.com/brief/x.md", expect="x")
    assert answer["checked"] is True and answer["verified"] is False
    assert "not on the allow-list" in answer["detail"]
    assert [row["status"] for row in calls(conn)] == ["refused"], "the refusal is still a fact"


def test_verify_of_a_page_without_a_expected_text_only_needs_a_200(conn):
    carrier = make_carrier(conn, status=200, body="anything")
    assert website.verify(conn, f"{SITE}/b.md", transport=carrier)["verified"] is True


# --------------------------------------------------------------------------- 4 to 6: the ladder


def push(conn, settings, *, brief_id="brf_1", environ=None, runner=None, transport=None, **kw):
    return website.push(
        conn,
        settings,
        brief_id=brief_id,
        environ=CONFIGURED if environ is None else environ,
        runner=runner,
        transport=transport,
        at=STAMP,
        **kw,
    )


def ready_payload(conn, settings, *, brief_id: str = "brf_1"):
    """A configured channel with this brief's export actually on disk, which is step three."""
    piece = pieces.load(conn, brief_id)
    write_export(settings, piece)
    return piece


def test_a_paused_system_records_the_pause_and_calls_nothing(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    run, seen = make_runner()
    controls.pause(conn, actor="owner", reason="weekend")
    result = push(conn, settings, runner=run, transport=make_carrier(conn))
    assert result.state == "held" and result.ok is False
    assert seen == [], "a pause that only stopped the scheduler would not be a pause"
    assert calls(conn) == []
    row = store.get(conn, "website", "brf_1")
    assert row["state"] == "held" and int(row["attempts"]) == 0
    assert controls.PAUSE_MESSAGE in result.detail
    assert controls.PAUSE_MESSAGE in row["error"] or "master pause" in row["error"]


def test_an_unconfigured_channel_defers_with_the_owners_steps(conn, settings, monkeypatch):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    run, seen = make_runner()
    result = push(conn, settings, environ={}, runner=run, transport=make_carrier(conn))
    assert result.state == "deferred"
    assert seen == [] and calls(conn) == []
    assert store.get(conn, "website", "brf_1")["state"] == "deferred"
    assert "LEXBRIEF" in result.detail or "wrangler" in result.detail


def test_an_empty_export_directory_defers_before_anything_is_sent(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    exports_directory(settings).mkdir(parents=True, exist_ok=True)
    run, seen = make_runner()
    result = push(conn, settings, runner=run, transport=make_carrier(conn))
    assert result.state == "deferred" and "holds nothing" in result.detail
    assert seen == []
    assert "scripts\\publish.cmd export" in result.detail


def test_a_directory_of_other_briefs_does_not_stand_in_for_this_one(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    folder = exports_directory(settings)
    folder.mkdir(parents=True)
    (folder / "2026-12-11-some-other-brief-b0.md").write_text("# old\n", encoding="utf-8")
    run, seen = make_runner()
    result = push(conn, settings, runner=run, transport=make_carrier(conn))
    assert result.state == "deferred"
    assert "never exported" in result.detail and "except it" in result.detail
    assert seen == [] and calls(conn) == []


def test_configured_is_not_the_same_as_opted_in(conn, settings, wrangler):
    """An automatic run needs the owner's per-platform opt-in; an owner's press does not."""
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    run, seen = make_runner()
    result = push(conn, settings, runner=run, transport=make_carrier(conn), automatic=True)
    assert result.state == "deferred" and seen == []
    assert "not opted in to automatic publishing" in result.detail
    assert "--i-understand" in result.detail
    # And the same call by a person goes through.
    result = push(conn, settings, runner=run, transport=make_carrier(conn, body=HEADLINE))
    assert result.state == "published" and result.attempts[-1] == "read-back"


def test_a_route_that_resolves_to_no_command_says_so(conn, settings, wrangler):
    """Readiness consults the environment while the command comes from settings; when the two
    disagree the row must say no command resolved rather than run an empty shell."""
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    split = dataclasses.replace(settings, deploy_command="")
    run, seen = make_runner(exit_code=0, output="never ran")
    result = push(
        conn,
        split,
        environ={
            "LEXBRIEF_DEPLOY_MODE": "custom",
            "LEXBRIEF_DEPLOY_COMMAND": "publish.cmd",
            "LEXBRIEF_PUBLIC_BASE_URL": SITE,
        },
        runner=run,
        transport=make_carrier(conn),
    )
    assert result.state == "deferred" and seen == []
    assert "no deploy command could be resolved" in result.error
    assert result.route == "custom"


def test_a_failing_deploy_keeps_the_tools_words_and_no_token(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    run, seen = make_runner(
        exit_code=1, output=f"ERROR: token {CF_TOKEN} rejected for account {CF_ACCOUNT}"
    )
    result = push(conn, settings, runner=run, transport=make_carrier(conn))
    assert result.state == "failed" and result.exit_code == 1
    assert "ERROR: token <redacted> rejected" in result.detail
    assert CF_TOKEN not in json.dumps(result.as_dict(), default=str)
    assert len(seen) == 1 and seen[0]["cwd"] == str(exports_directory(settings))
    ledger = calls(conn)
    assert [row["status"] for row in ledger] == ["error"]
    assert CF_TOKEN not in ledger[0]["detail"] and CF_ACCOUNT not in ledger[0]["detail"]
    assert ledger[0]["cost_inr"] == 0
    row = store.get(conn, "website", "brf_1")
    assert row["state"] == "failed" and int(row["attempts"]) == 1
    assert row["error"] == "the deploy command exited 1"
    assert row["url"] == "", "a first attempt that failed has no live page to point at"


def test_a_verified_publish_is_the_only_row_that_claims_the_page_is_live(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    piece = ready_payload(conn, settings)
    result = push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, status=200, body=f"# {HEADLINE}\n\nBody"),
    )
    assert result.state == "published" and result.verified is True and result.ok is True
    assert result.url == piece.target_url(SITE)
    row = store.get(conn, "website", "brf_1")
    assert row["state"] == "published" and int(row["verified"]) == 1
    assert row["url"] == result.url and row["published_at"]
    assert int(row["cost_inr"]) == 0
    assert [c["status"] for c in calls(conn)] == ["ok", "ok"]


def test_a_successful_deploy_that_cannot_be_read_back_says_both(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    result = push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, status=404, body="gone"),
    )
    assert result.state == "published" and result.verified is False
    assert "the deploy command succeeded but the page could not be confirmed" in result.detail
    row = store.get(conn, "website", "brf_1")
    assert int(row["verified"]) == 0
    assert "gone" in row["verify_detail"], "the site's answer is the reason it is unverified"


def test_a_deploy_that_could_never_be_verified_is_not_called_configured(conn, settings, wrangler):
    """The git route works without an origin, but a publish nobody can read back is a weaker claim,
    so the channel asks for one variable instead of recording unverified rows forever."""
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    run, seen = make_runner()
    result = push(
        conn,
        settings,
        environ={"LEXBRIEF_DEPLOY_MODE": "git"},
        runner=run,
        transport=None,
    )
    assert result.state == "deferred" and seen == [] and calls(conn) == []
    assert "LEXBRIEF_PUBLIC_BASE_URL" in result.detail
    assert result.attempts == ["controls", "credentials"]


def test_a_verified_read_back_needs_the_origin_and_names_the_route_that_ran(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    result = push(
        conn,
        settings,
        environ={"LEXBRIEF_DEPLOY_MODE": "git", "LEXBRIEF_PUBLIC_BASE_URL": SITE},
        runner=make_runner()[0],
        transport=make_carrier(conn, body=HEADLINE),
    )
    assert result.state == "published" and result.verified is True
    assert result.route == "git", "the row names the mode that ran, not the readiness option"
    assert "git push" in result.command
    assert store.get(conn, "website", "brf_1")["detail"]["route"] == "git"


def test_one_push_counts_as_one_attempt_whatever_it_ends_as(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    push(conn, settings, runner=make_runner(1, "nope")[0], transport=make_carrier(conn))
    assert int(store.get(conn, "website", "brf_1")["attempts"]) == 1
    push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, body=HEADLINE),
    )
    row = store.get(conn, "website", "brf_1")
    assert int(row["attempts"]) == 2, "two pushes, two attempts — not four"
    assert row["state"] == "published" and int(row["verified"]) == 1


def test_a_later_failure_does_not_unpublish_a_page_that_is_still_live(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, body=HEADLINE),
    )
    before = store.get(conn, "website", "brf_1")
    controls.pause(conn, actor="owner", reason="weekend")
    push(conn, settings, runner=make_runner()[0], transport=make_carrier(conn))
    after = store.get(conn, "website", "brf_1")
    assert after["state"] == "held"
    assert after["url"] == before["url"], "the pause stopped this push, not the page"
    assert int(after["verified"]) == 1
    assert int(after["attempts"]) == 1, "a held call is not an attempt"
    controls.resume(conn, actor="owner", reason="back")
    push(conn, settings, runner=make_runner(1, "boom")[0], transport=make_carrier(conn))
    again = store.get(conn, "website", "brf_1")
    assert again["state"] == "failed" and again["url"] == before["url"]


def test_the_stages_a_push_passed_through_are_recorded_in_order(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    result = push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, body=HEADLINE),
    )
    assert result.attempts == ["controls", "credentials", "inventory", "deploy", "read-back"]
    assert result.route == "cloudflare"
    assert result.files == 1 and result.payload_bytes > 0
    # A shell deploy has no quota answer to give, and inventing one is forbidden.
    assert result.quota_reported == NOT_EXPOSED
    assert result.checks[0]["verified"] is True


def test_no_path_through_the_channel_can_record_a_cost(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    for runner in (make_runner(0, "ok"), make_runner(1, "bad")):
        push(conn, settings, runner=runner[0], transport=make_carrier(conn, body=HEADLINE))
    blob = json.dumps(
        [dict(r) for r in conn.execute("SELECT * FROM publications")]
        + [dict(r) for r in conn.execute("SELECT * FROM provider_calls")]
    )
    assert '"cost_inr": 0' in blob
    assert CF_TOKEN not in blob and CF_ACCOUNT not in blob
    for row in conn.execute("SELECT cost_inr FROM provider_calls"):
        assert float(row["cost_inr"]) == 0.0


def test_the_command_on_the_row_is_scrubbed_before_it_is_stored(conn, settings, monkeypatch):
    """A secret inside the configured command must not reach the ledger."""
    monkeypatch.setattr(
        credentials, "_which", lambda name: "C:\\node\\wrangler.cmd" if name == "wrangler" else ""
    )
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    secret = "super_secret_pages_key_123"
    env = {**CONFIGURED, "LEXBRIEF_PAGES_COMMAND": f"deploy --key={secret} {{exports}}"}
    result = push(
        conn, settings, environ=env, runner=make_runner()[0], transport=make_carrier(conn)
    )
    blob = json.dumps([dict(r) for r in conn.execute("SELECT * FROM publications")])
    assert secret not in blob
    assert "deploy --key=<redacted>" in blob, "the row still says what it ran"
    assert secret not in json.dumps(result.as_dict(), default=str)
    assert "deploy --key=<redacted>" in result.command


# ------------------------------------------------------------------------------- 7: rendering


def test_markdown_of_a_fresh_result_reads_as_a_publish_report(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    result = push(
        conn,
        settings,
        runner=make_runner()[0],
        transport=make_carrier(conn, body=HEADLINE),
    )
    text = "\n".join(website.render_markdown(result))
    assert "**website** — published, verified" in text
    assert "- url: https://mohiths-brief.pages.dev/brief/" in text
    assert "- read-back: read back from the deployed site, headline present" in text
    assert "- cost: 0.00 INR" in text
    assert "route: `cloudflare`" in text


def test_markdown_of_a_stored_row_says_the_same_facts_without_a_dict(conn, settings, wrangler):
    add_brief(conn, "brf_1")
    ready_payload(conn, settings)
    push(conn, settings, runner=make_runner(1, "rate limited by the vendor")[0],
         transport=make_carrier(conn))
    lines = website.render_markdown(store.get(conn, "website", "brf_1"))
    text = "\n".join(lines)
    assert "**website** — failed" in text
    assert "- meaning: attempted, and the answer was no" in text
    assert "rate limited by the vendor" in text
    assert "- attempts: 1" in text
    assert "- cost: 0.00 INR" in text
    assert not any(line.lstrip().startswith("{") for line in lines), "a row must not print as a dict"


def test_markdown_of_a_deferred_row_points_at_the_state_it_is_waiting_on(conn, settings, monkeypatch):
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    add_brief(conn, "brf_1")
    push(conn, settings, environ={}, runner=make_runner()[0])
    text = "\n".join(website.render_markdown(store.get(conn, "website", "brf_1")))
    assert "**website** — deferred" in text
    assert "- meaning: not now: credentials, quota or a missing dependency" in text
