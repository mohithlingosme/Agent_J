"""The Phase 6 panel: master pause, per-channel opt-in, publication states, and a ship press.

Six promises, each one a thing that would be bad to lose silently:

* **The page is a control surface, not a report.** Every fact it prints is read from the module that
  owns it, so a panel and a CLI cannot drift into describing the same ledger two ways.
* **The switch that stops everything is the loudest thing on it,** and the dashboard and the nav know
  its state too, because an owner who does not open the page still has to know nothing will go out.
* **Nothing is opted in by accident.** A checkbox and a written reason are what the control module
  asks for, and the panel passes them through rather than softening them.
* **A press is a person's action,** recorded as one: ``marked_posted`` stays distinct from
  ``published``, and an owner's word stays unverified in the ledger.
* **The heavy work queues.** A deploy or a deck is one job at a time, and the page comes back.
* **No route reaches the network that the controls did not allow.** Sockets are booby-trapped in this
  file, so a pause that leaked would fail here before it failed on a live site.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from lexbrief.actionlog import read_actions
from lexbrief.admin import auth
from lexbrief.admin.panel import create_app
from lexbrief.config import Settings
from lexbrief.distribute import controls, http, packages, store
from lexbrief.storage.repo import connect
from test_admin_panel import PASSWORD, _settings, _token
from test_distribute_ship import add_brief

BRIEF = "brf_pnl0000001"


def boom(*args, **kwargs):
    raise AssertionError(f"the panel reached for the network: {args[:2]}")


def _offline(monkeypatch) -> None:
    """No route in this file is allowed to open a socket or call a platform API."""
    monkeypatch.setattr(http.Transport, "request", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


def _app(settings: Settings):
    """The app and a localhost test client together, so a test can read the job queue."""
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return app, client


def _with_brief(settings: Settings, brief_id: str = BRIEF, **state) -> str:
    connection = connect(settings.database_file)
    try:
        add_brief(connection, brief_id, **state)
    finally:
        connection.close()
    return brief_id


def _logged_in(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _with_brief(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    app, client = _app(settings)
    page = client.get("/login")
    signed = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert signed.status_code == 302
    return settings, app, client


def _csrf(client) -> str:
    return _token(client.get("/distribute").text)


def _flash(reply) -> tuple[str, str]:
    """The flashed sentence and its level, decoded.

    ``flash_url`` percent-encodes, so a test that matched on ``+`` would be matching a form the panel
    never produces. Reading the query parameter back gives the sentence an owner actually reads.
    """
    query = parse_qs(urlparse(reply.headers["Location"]).query)
    return unquote((query.get("msg") or [""])[0]), (query.get("level") or [""])[0]


def _finish(app, location, *, limit: int = 900):
    """Follow a queued job to its end, without pretending to know how long a deploy takes."""
    jobs = app.extensions["lexbrief"]["jobs"]
    job = jobs.get(location.split("/jobs/")[-1])
    assert job is not None, "the panel redirected to a job that does not exist"
    for _ in range(limit):
        if not job.running:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job.id} never finished ({job.error or job.message})")


def _row(settings, platform: str, brief_id: str = BRIEF) -> dict:
    connection = connect(settings.database_file)
    try:
        return store.get(connection, platform, brief_id) or {}
    finally:
        connection.close()


def _counts(settings) -> dict:
    connection = connect(settings.database_file)
    try:
        return store.counts(connection)
    finally:
        connection.close()


def _actions(settings, limit: int = 40) -> list[dict]:
    return read_actions(settings, limit=limit)


def _pause_of(settings) -> dict:
    connection = connect(settings.database_file)
    try:
        return controls.state(connection)
    finally:
        connection.close()


# --------------------------------------------------------------------------- the page itself


def test_the_channels_page_belongs_to_a_signed_in_owner(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _with_brief(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    _, client = _app(settings)
    assert client.get("/distribute").status_code == 302
    page = client.get("/login")
    client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert client.get("/distribute").status_code == 200


def test_the_page_refuses_a_client_that_is_not_localhost(monkeypatch, tmp_path):
    """The distribution controls are the most consequential routes in the panel."""
    settings = _settings(monkeypatch, tmp_path)
    _with_brief(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "10.0.0.8"
    assert client.get("/distribute").status_code == 403


def test_a_post_without_the_session_token_is_refused(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    assert client.post("/distribute/pause", data={"reason": "no token"}).status_code == 400
    assert _pause_of(settings)["paused"] is False, "the refusal ran before the route body"


def test_the_page_lists_the_five_channels_the_ledger_knows(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        store.record(connection, platform="rss", brief_id=BRIEF, state="package_ready")
    finally:
        connection.close()
    page = client.get("/distribute")
    assert page.status_code == 200
    for name in store.PLATFORMS:
        assert f"<strong>{name}</strong>" in page.text, f"{name} is missing from the tables"
    for heading in ("Master pause", "Publication ledger", "Per-channel controls", "Publication rows"):
        assert heading in page.text
    assert "Mark as posted" in page.text, "a recorded row has to offer the owner's own verb"


def test_the_page_defaults_to_a_published_brief_rather_than_an_empty_picker(
    monkeypatch, tmp_path
):
    _, _, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/distribute")
    assert f'name="brief_id" value="{BRIEF}"' in page.text
    assert "Packages and shipping for one brief" in page.text
    assert "not shippable" not in page.text, "the seeded brief is approved and published"


def test_the_panel_reports_the_same_ledger_numbers_the_cli_prints(monkeypatch, tmp_path):
    """The panel is not allowed its own arithmetic: one table, one set of totals.

    :func:`lexbrief.distribute.store.counts` is what ``scripts\\distribute.cmd log`` adds up, so
    comparing the rendered page against it is the cheapest way to catch a second implementation of the
    totals appearing here.
    """
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        store.record(
            connection, platform="website", brief_id=BRIEF, state="published", verified=True
        )
        store.record(connection, platform="linkedin", brief_id=BRIEF, state="package_ready")
    finally:
        connection.close()
    counts = _counts(settings)
    assert counts["total"] == 2 and counts["out"] == 1 and counts["verified"] == 1
    page = client.get("/distribute")
    for value in (counts["total"], counts["out"], counts["held"], counts["verified"]):
        assert f"<strong>{value}</strong>" in page.text
    assert "checked" in page.text and "a file measured here or a page read back" in page.text


# ------------------------------------------------------------------------- the master pause


def test_pause_and_resume_round_trip_the_control_row_and_the_audit_log(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    token = _csrf(client)

    held = client.post("/distribute/pause", data={"csrf": token, "reason": "holiday"})
    assert held.status_code == 302
    message, level = _flash(held)
    assert level == "warn", "a pause is a decision, not a fault"
    assert "Nothing leaves this machine until you release it" in message
    assert "packages still build" in message, "the pause must not read as a work stoppage"
    state = _pause_of(settings)
    assert state["paused"] is True
    assert state["reason"] == "holiday"
    assert state["actor"] == "editor"
    assert state["blocked_platforms"] == list(store.PLATFORMS)

    row = next(item for item in _actions(settings) if item["action"] == "pause")
    assert row["status"] == "paused"
    assert row["actor"] == "editor"
    assert "holiday" in row["detail"]

    back = client.post("/distribute/resume", data={"csrf": token, "reason": "back"})
    assert back.status_code == 302
    assert "Nothing sends by itself" in _flash(back)[0]
    assert _pause_of(settings)["paused"] is False
    assert any(item["action"] == "resume" for item in _actions(settings))


def test_a_channel_held_on_its_own_row_stays_separate_from_the_master_pause(
    monkeypatch, tmp_path
):
    """One channel's hold is a different fact from the switch that stops everything."""
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    client.post(
        "/distribute/pause",
        data={"csrf": _csrf(client), "platform": "youtube", "reason": "codec trouble"},
    )
    state = _pause_of(settings)
    assert state["paused"] is False, "one channel's hold is not the master switch"
    assert state["blocked_platforms"] == ["youtube"]
    assert state["platforms"]["youtube"]["reason"] == "codec trouble"
    assert state["platforms"]["website"]["blocked"] is False

    page = client.get("/distribute")
    assert "Held right now: youtube" in page.text
    assert "Master pause is ON" not in page.text
    assert "Held on its own row" in page.text


def test_the_dashboard_and_the_nav_carry_the_pause(monkeypatch, tmp_path):
    _, _, client = _logged_in(monkeypatch, tmp_path)
    assert "Master pause is ON" not in client.get("/").text

    client.post("/distribute/pause", data={"csrf": _csrf(client), "reason": "offline"})
    home = client.get("/").text
    assert "Master pause is ON — nothing will be published." in home
    assert "Channel controls" in home
    badge = home.split('href="/distribute"')[1].split("</a>")[0]
    assert "held" in badge, "the nav has to say the switch is thrown before the page is opened"
    assert "ledger:" in home, "the published tile carries the ledger's own numbers"


def test_the_dashboard_survives_a_database_with_no_publication_table(monkeypatch, tmp_path):
    """A missing table is a bad reason to blank the page an owner checks first.

    The Channels page is allowed to fail loudly there — it is the page *about* those tables. The
    dashboard only borrows two numbers from them, and it is the route that has to answer even when a
    migration did not run.
    """
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        connection.execute("DROP TABLE publications")
        connection.commit()
    finally:
        connection.close()
    home = client.get("/")
    assert home.status_code == 200
    assert "Pending review" in home.text


# ---------------------------------------------------------------------------- the opt-in switch


def test_opting_in_without_the_checkbox_changes_nothing_and_says_why(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post(
        "/distribute/auto",
        data={"csrf": _csrf(client), "platform": "website", "action": "on", "reason": "safe"},
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "warn", "the module asked; nothing went wrong"
    assert "needs confirmation" in message, "the control module's own words, not a paraphrase"
    assert "--i-understand" in message
    assert "Tick the box" in message, (
        "the sentence names a CLI flag, so the flash must say where it lives in the browser"
    )
    assert _pause_of(settings)["automatic_platforms"] == []
    assert not any(item["action"] == "auto" for item in _actions(settings))


def test_opting_in_with_the_checkbox_and_a_reason_writes_the_row(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post(
        "/distribute/auto",
        data={
            "csrf": _csrf(client),
            "platform": "website",
            "action": "on",
            "reason": "the deploy is idempotent",
            "i_understand": "yes",
        },
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert message.startswith("website unattended publishing is ON.")
    assert level == "warn", "an owner opting a channel in is a decision worth a second look"
    state = _pause_of(settings)
    assert state["automatic_platforms"] == ["website"]
    assert state["platforms"]["website"]["actor"] == "editor"
    row = next(item for item in _actions(settings) if item["action"] == "auto")
    assert row["status"] == "opted_in"
    assert "the deploy is idempotent" in row["detail"]
    assert "automatic publishing is on for: website" in client.get("/distribute").text


def test_opting_in_without_a_reason_is_refused_the_same_way(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post(
        "/distribute/auto",
        data={"csrf": _csrf(client), "platform": "rss", "action": "on", "i_understand": "yes"},
    )
    message, level = _flash(reply)
    assert level == "warn"
    assert "needs a written reason" in message
    assert "Nothing was changed." in message
    assert _pause_of(settings)["automatic_platforms"] == []


def test_opting_out_needs_neither_box_nor_reason(monkeypatch, tmp_path):
    """Turning a channel off is the safe direction, so it must never be the one that stalls."""
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        controls.set_automatic(
            connection,
            "website",
            enabled=True,
            actor="editor",
            confirm=True,
            reason="opted in for the test",
        )
    finally:
        connection.close()
    reply = client.post(
        "/distribute/auto", data={"csrf": _csrf(client), "platform": "website", "action": "off"}
    )
    message, level = _flash(reply)
    assert message.startswith("website unattended publishing is off.")
    assert level == "ok"
    assert _pause_of(settings)["automatic_platforms"] == []
    row = next(item for item in _actions(settings) if item["action"] == "auto")
    assert row["status"] == "opted_out"


def test_a_manual_route_still_says_a_schedule_will_not_press_it(monkeypatch, tmp_path):
    """A channel's control row can be opted in while its catalogue entry says a person must press it.

    Showing only the first half would let an owner believe the nightly run posts to LinkedIn, which is
    the one promise this build must not break.
    """
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post(
        "/distribute/auto",
        data={
            "csrf": _csrf(client),
            "platform": "linkedin",
            "action": "on",
            "reason": "remember that I want this",
            "i_understand": "yes",
        },
    )
    message, _ = _flash(reply)
    assert "manual route" in message
    assert "a scheduled run will still defer it" in message
    assert _pause_of(settings)["automatic_platforms"] == ["linkedin"]
    note = next(
        (
            line
            for line in client.get("/distribute").text.splitlines()
            if "Manual by design:" in line
        ),
        "",
    )
    assert "linkedin" in note, "the note has to name the channel the owner just opted in"


# ------------------------------------------------------------------------------ the ledger rows


def test_mark_posted_records_the_owners_word_and_not_a_check(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post(
        f"/distribute/linkedin/{BRIEF}/mark-posted",
        data={
            "csrf": _csrf(client),
            "url": "https://linkedin.com/feed/x",
            "note": "uploaded from the deck folder",
        },
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "ok"
    assert "marked posted on the owner's word" in message
    assert "counts it unverified" in message
    row = _row(settings, "linkedin")
    assert row["state"] == "marked_posted"
    assert row["url"] == "https://linkedin.com/feed/x"
    assert int(row["verified"]) == 0, "an owner's word is not a measurement this build made"
    assert int(row["attempts"]) == 0, "nothing was reached, so no attempt happened"
    assert row["published_at"], "a marked post did go out, so the ledger stamps when"
    assert "did not read the post back" in row["verify_detail"]
    assert row["detail"]["note"] == "uploaded from the deck folder"
    assert "the owner posted it by hand and said so" in client.get("/distribute").text
    audit = next(item for item in _actions(settings) if item["action"] == "mark_posted")
    assert audit["status"] == "marked"
    assert audit["brief_id"] == BRIEF
    assert "https://linkedin.com/feed/x" in audit["detail"]


def test_mark_posted_will_not_overwrite_a_platforms_answer_unless_told_to(monkeypatch, tmp_path):
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        store.record(
            connection,
            platform="website",
            brief_id=BRIEF,
            state="published",
            url="https://live.example/page",
            verified=True,
        )
    finally:
        connection.close()
    token = _csrf(client)

    refused = client.post(
        f"/distribute/website/{BRIEF}/mark-posted",
        data={"csrf": token, "url": "https://elsewhere.example"},
    )
    message, level = _flash(refused)
    assert level == "error", "a channel that already answered is not a warning"
    assert "already recorded as published by the platform" in message
    assert "https://live.example/page" in message, "the refusal names the row it protected"
    assert "replace" in message, "the flash must point at the box that means --force here"
    kept = _row(settings, "website")
    assert kept["state"] == "published"
    assert kept["url"] == "https://live.example/page", "a refusal changes nothing"
    assert int(kept["verified"]) == 1, "the platform's own answer stays checked"

    client.post(
        f"/distribute/website/{BRIEF}/mark-posted",
        data={"csrf": token, "url": "https://elsewhere.example", "force": "yes"},
    )
    replaced = _row(settings, "website")
    assert replaced["state"] == "marked_posted"
    assert int(replaced["verified"]) == 0, "a checked file is not a checked post on someone's site"
    assert replaced["detail"]["replaces"] == "published"


def test_mark_posted_with_no_url_keeps_the_address_the_ledger_already_had(monkeypatch, tmp_path):
    """No invention, no erasure: an owner marking a post without the link must not lose it."""
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        store.record(
            connection,
            platform="linkedin",
            brief_id=BRIEF,
            state="package_ready",
            url="https://linkedin.com/earlier",
        )
    finally:
        connection.close()
    client.post(f"/distribute/linkedin/{BRIEF}/mark-posted", data={"csrf": _csrf(client)})
    assert _row(settings, "linkedin")["url"] == "https://linkedin.com/earlier"


def test_mark_posted_for_an_unapproved_brief_is_a_flash_not_a_crash(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _with_brief(settings, "brf_draft0001", review_status="pending", publish_status="pending")
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    _, client = _app(settings)
    page = client.get("/login")
    client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    reply = client.post(
        "/distribute/linkedin/brf_draft0001/mark-posted", data={"csrf": _csrf(client)}
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "error"
    assert "brf_draft0001" in message
    assert _row(settings, "linkedin", "brf_draft0001") == {}


def test_an_unknown_channel_in_a_route_url_is_a_flash_not_a_crash(monkeypatch, tmp_path):
    _, _, client = _logged_in(monkeypatch, tmp_path)
    token = _csrf(client)
    for reply in (
        client.post("/distribute/mastodon/x/mark-posted", data={"csrf": token}),
        client.post("/distribute/mastodon/x/open-folder", data={"csrf": token}),
        client.post("/distribute/pause", data={"csrf": token, "platform": "mastodon"}),
        client.post("/distribute/resume", data={"csrf": token, "platform": "mastodon"}),
        client.post("/distribute/auto", data={"csrf": token, "platform": "mastodon"}),
    ):
        assert reply.status_code == 302
        message, level = _flash(reply)
        assert level in {"error", "warn"}
        assert "mastodon" in message or "which channel" in message


def test_an_open_folder_press_records_the_folder_the_owner_was_shown(monkeypatch, tmp_path):
    """The three answers an Explorer press can give, and which one the audit trail tells.

    ``POST /distribute/<platform>/<brief_id>/open-folder`` was the one write on this page that named
    nobody, while :func:`lexbrief.admin.panel.studio_media_open` has always recorded the folder it handed
    to Explorer -- so #69g's route audit found an outlier rather than a different design. The record is
    written inside ``open_folder``, which is also what lets the two refusals read as refusals. The second
    one is the reason this route needed its own guard: a channel with no package answers an *empty* folder
    string, and an empty path resolves to whatever directory the panel was started from. Without the
    guard the press would open the source tree and log it as the package folder.
    """
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    _offline(monkeypatch)
    token = _csrf(client)
    shown: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: shown.append(str(path)), raising=False)

    assert client.post(f"/distribute/linkedin/{BRIEF}/open-folder", data={}).status_code == 400

    # A deck folder that has a name and was never built.
    absent = client.post(f"/distribute/linkedin/{BRIEF}/open-folder", data={"csrf": token})
    assert absent.status_code == 302
    message, level = _flash(absent)
    assert level == "error" and "Folder not found" in message, message
    assert shown == [], "a press on an absent folder opened a window anyway"

    # An Instagram pack that does not exist at all, which ``packages`` reports as no folder.
    nothing = client.post(f"/distribute/instagram/{BRIEF}/open-folder", data={"csrf": token})
    message, level = _flash(nothing)
    assert level == "error" and "no Instagram pack" in message, message
    assert shown == [], "an empty path was resolved and opened"

    rows = [row for row in _actions(settings) if row["action"] == "distribute"]
    assert len(rows) == 2 and all(row["status"] == "open-refused" for row in rows), rows
    assert all(row["actor"] == "editor" and row["brief_id"] == BRIEF for row in rows), rows
    assert {row["platform"] for row in rows} == {"linkedin", "instagram"}, rows

    built = _finish(
        app,
        client.post(
            "/distribute/packages",
            data={"csrf": token, "brief_id": BRIEF, "platform": ["website"]},
        ).headers["Location"],
    )
    assert built.status == "ok", built.error
    measured = packages.location(settings, "website", brief_id=BRIEF)
    folder = Path(measured["directory"]).resolve()
    # The website channel has no builder, so the package job writes a ledger row and no tree: the folder
    # it names is the export tree that approve/deploy creates, and here it is still absent. That is the
    # case the route has to survive, which is why the refusals above read as refusals.
    assert folder.is_dir() is False, measured["why"]
    assert measured["exists"] is False
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html>\n", encoding="utf-8")

    opened = client.post(f"/distribute/website/{BRIEF}/open-folder", data={"csrf": token})
    message, level = _flash(opened)
    assert level == "ok", message
    if shown:
        assert Path(shown[0]).resolve() == folder, "the window and the record disagree"
    fresh = [row for row in _actions(settings) if row["action"] == "distribute"]
    assert len(fresh) == 3 and fresh[0]["status"] == "opened", fresh
    assert Path(fresh[0]["detail"]).resolve() == folder, fresh[0]["detail"]
    assert fresh[0]["platform"] == "website" and fresh[0]["actor"] == "editor", fresh[0]


def test_a_filter_that_names_nothing_the_ledger_knows_is_dropped(monkeypatch, tmp_path):
    """A typo in an editable URL is neither a server error nor a silently empty table."""
    settings, _, client = _logged_in(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    try:
        store.record(connection, platform="linkedin", brief_id=BRIEF, state="package_ready")
    finally:
        connection.close()
    bogus = client.get("/distribute?platform=mastodon&state=nonsense")
    assert bogus.status_code == 200
    assert "package_ready" in bogus.text, "unknown filters drop out instead of hiding the rows"
    assert _counts(settings)["total"] == 1

    narrow = client.get("/distribute?platform=linkedin")
    assert "package_ready" in narrow.text
    empty = client.get("/distribute?platform=rss")
    assert "No publication rows" in empty.text


# ------------------------------------------------------------------- the ship and package jobs


def test_the_ship_press_queues_a_job_and_reports_the_cli_lines(monkeypatch, tmp_path):
    """The response is a redirect to a job, and what an owner reads is the ship report itself."""
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    _offline(monkeypatch)

    # ``deck`` is deliberately absent: drawing a carousel is up to eight Chromium launches, and no
    # unit test on an 8 GB host should be the thing that starts one.
    reply = client.post("/distribute/ship", data={"csrf": _csrf(client), "brief_id": BRIEF})
    assert reply.status_code == 302
    assert "/jobs/" in reply.headers["Location"]
    job = _finish(app, reply.headers["Location"])
    assert job.status == "ok", job.error
    lines = "\n".join(job.result["lines"])
    assert f"ship {BRIEF}" in lines
    assert "website" in lines and "linkedin" in lines
    assert "cost: 0.00 INR" in lines

    page = client.get(f"/jobs/{job.id}")
    assert page.status_code == 200
    assert "Back to channels" in page.text

    row = next(item for item in _actions(settings) if item["action"] == "ship")
    assert row["brief_id"] == BRIEF and row["actor"] == "editor"
    assert row["status"] in {"ok", "partial"}
    connection = connect(settings.database_file)
    try:
        rows = store.list_rows(connection)
    finally:
        connection.close()
    assert rows, "a ship run leaves at least one ledger row"
    assert all(float(entry["cost_inr"]) == 0.0 for entry in rows)


def test_a_ship_press_while_paused_writes_held_rows_and_opens_no_socket(monkeypatch, tmp_path):
    """The pause is the promise this phase exists to keep, tested through the browser path.

    The run still happens — that is what a ``held`` row *is* — and the deploy command and the platform
    APIs are never reached. Greying the button out instead would leave the owner with no ledger line
    for tonight and no way to see what the pause cost.
    """
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    _offline(monkeypatch)
    token = _csrf(client)
    client.post("/distribute/pause", data={"csrf": token, "reason": "nothing tonight"})

    ship_reply = client.post("/distribute/ship", data={"csrf": token, "brief_id": BRIEF})
    job = _finish(app, ship_reply.headers["Location"])
    assert job.status == "ok", job.error
    states = {name: _row(settings, name).get("state") for name in store.PLATFORMS}
    assert "held" in states.values(), states
    assert "published" not in states.values()
    assert any("master pause" in line for line in job.result["lines"])
    assert _counts(settings)["out"] == 0


def test_the_package_job_builds_files_and_records_that_it_sent_nothing(monkeypatch, tmp_path):
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    _offline(monkeypatch)
    reply = client.post(
        "/distribute/packages",
        data={"csrf": _csrf(client), "brief_id": BRIEF, "platform": ["website", "rss"]},
    )
    assert reply.status_code == 302
    job = _finish(app, reply.headers["Location"])
    assert job.status == "ok", job.error
    assert job.result["brief_id"] == BRIEF
    assert job.result["summary"].startswith("ready:")
    assert _row(settings, "website"), "a channel the owner ticked gets a row"
    assert _row(settings, "rss"), "a channel the owner ticked gets a row"
    assert _row(settings, "linkedin") == {}, "a channel left unticked is not touched"
    row = next(item for item in _actions(settings) if item["action"] == "packages")
    assert "nothing was sent" in row["detail"]
    assert _counts(settings)["out"] == 0, "a package run must not put anything out"


def test_a_ship_press_for_no_brief_is_a_flash_not_a_job(monkeypatch, tmp_path):
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    reply = client.post("/distribute/ship", data={"csrf": _csrf(client)})
    message, level = _flash(reply)
    assert message == "Pick a brief first."
    assert level == "warn"
    assert app.extensions["lexbrief"]["jobs"].active() is None
    assert _counts(settings)["total"] == 0


def test_two_presses_at_once_are_refused_rather_than_queued(monkeypatch, tmp_path):
    """One job at a time is the whole machine's rule, and the panel is where it gets pressed."""
    settings, app, client = _logged_in(monkeypatch, tmp_path)
    _offline(monkeypatch)
    jobs = app.extensions["lexbrief"]["jobs"]
    release = threading.Event()
    block = jobs.submit("hold", "blocking job", lambda job: release.wait(30))
    try:
        reply = client.post("/distribute/ship", data={"csrf": _csrf(client), "brief_id": BRIEF})
        assert reply.status_code == 302
        assert "/jobs/" not in reply.headers["Location"], "the second press must not queue up"
        message, level = _flash(reply)
        assert level == "error"
        assert "blocking job" in message and "still running" in message
        assert _counts(settings)["total"] == 0, "a refused press wrote no ledger row"
    finally:
        release.set()
        assert _finish(app, f"/jobs/{block.id}").status == "ok"
    assert jobs.active() is None, "a refusal must not wedge the queue"

    again = client.post("/distribute/packages", data={"csrf": _csrf(client), "brief_id": BRIEF})
    assert "/jobs/" in again.headers["Location"]
    assert _finish(app, again.headers["Location"]).status == "ok"
