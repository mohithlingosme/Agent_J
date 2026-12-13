"""Panel access control, CSRF, approve/reject routes and media containment.

The last section is #69g's, and it exists because of a count: ``panel.py`` registers 66 rules, and
``.scratch/audit_panel_routes.py`` found nine of them named nowhere in :file:`tests/` -- the
dashboard's backup button, four Instagram pack controls, both generate buttons, YouTube's download
and its delete. Six of the nine write a file, a folder or a job row. They are older than #69's
sixteen presses, which is the reason they were never noticed: every one arrived with a module test
that called the same function directly, so the *behaviour* was covered while the *route* that calls
it was not. What the new cases add is the route's own cost -- that a tokenless press spends
nothing, that an empty form queues nothing, that a generate press returns while its work is still
running, and that a refusal leaves the stored choice alone.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from lexbrief.actionlog import read_actions
from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.social.common import SocialError
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-08T10:00:00+00:00"
PASSWORD = "correct horse battery"


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    return Settings.from_env()


def _record(article_id: str = "a1") -> dict:
    return {
        "article_id": article_id,
        "source": "barandbench",
        "domain": "law",
        "url": f"https://example.test/{article_id}",
        "canonical_url": f"https://example.test/{article_id}",
        "title": "Court holds founder liable",
        "author": "",
        "published_at": "2026-11-08T09:00:00+00:00",
        "summary": "",
        "cleaned_text": "The court held the founder liable for fraudulent trading.",
        "content_hash": f"hash-{article_id}",
        "content_chars": 60,
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _seed(settings: Settings) -> None:
    repo = Repository(connect(settings.database_file))
    try:
        repo.insert_article(_record())
        repo.create_event(event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW)
        repo.attach_article(event_id="evt_1", article=_record(), similarity=1.0, now=NOW)
        repo.upsert_brief(
            {
                "brief_id": "brf_evt_1",
                "event_id": "evt_1",
                "model": "deepseek-r1:latest",
                "prompt_version": "v3",
                "status": "ok",
                "headline": "Court holds founder liable",
                "lead": "A court held the founder liable.",
                "what_happened": "The judgment followed an investigation.",
                "body": "A court held the founder liable.\n\nThe judgment followed an investigation.",
                "why_it_matters": "The ruling changes the winding up.",
                "key_points": ["Liability established"],
                "caveats": [],
                "word_count": 20,
                "source_count": 0,
                "context": {},
                "raw_output": "{}",
                "error": "",
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
    finally:
        repo.conn.close()


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, password: str = PASSWORD) -> None:
    page = client.get("/login")
    assert page.status_code == 200
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": password},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def test_login_page_and_localhost_only_guards(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    page = client.get("/login")
    assert page.status_code == 200
    assert "No admin is configured" in page.text

    assert client.get("/", follow_redirects=False).status_code == 302
    assert client.get("/login", headers={"Host": "evil.example"}).status_code == 403

    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    assert "No admin is configured" not in page.text
    assert "Admin ID" in page.text


def test_login_bad_password_and_missing_csrf(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)

    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": "wrong wrong"},
    )
    assert response.status_code == 401
    assert "Invalid credentials" in response.text

    response = client.post(
        "/login", data={"admin_id": "editor", "password": PASSWORD}
    )
    assert response.status_code == 400


def test_login_form_stays_valid_across_tabs_with_totp(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", PASSWORD, totp_secret=secret)
    client = _client(settings)
    first = client.get("/login")
    second = client.get("/login")
    assert _token(first.text) == _token(second.text)
    response = client.post("/login", data={
        "csrf": _token(first.text), "admin_id": "editor", "password": PASSWORD,
        "totp": auth.totp_code(secret),
    })
    assert response.status_code == 302
    assert client.get("/").status_code == 200


def test_expired_login_returns_fresh_form_without_checking_credentials(monkeypatch, tmp_path):
    from lexbrief.admin.panel import LOGIN_CSRF_COOKIE

    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    page = client.get("/login")
    client.delete_cookie(LOGIN_CSRF_COOKIE)
    stale = client.post("/login", data={
        "csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD,
    })
    assert stale.status_code == 400
    assert "form has been refreshed" in stale.text
    assert "Sign in" in stale.text
    assert PASSWORD not in stale.text
    assert not (settings.admin_root / "login_state.json").exists()
    assert client.get_cookie(SESSION_COOKIE) is None
    token = _token(stale.text)
    assert token != _token(page.text)
    assert client.get_cookie(LOGIN_CSRF_COOKIE).value == token
    retry = client.post("/login", data={
        "csrf": token, "admin_id": "editor", "password": PASSWORD,
    })
    assert retry.status_code == 302


def test_failed_password_does_not_invalidate_other_login_tabs(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    token = _token(client.get("/login").text)
    failed = client.post("/login", data={
        "csrf": token, "admin_id": "editor", "password": "wrong password",
    })
    assert failed.status_code == 401
    assert _token(failed.text) == token
    # Mismatched tokens are still refused, never bypassed.
    rejected = client.post("/login", data={
        "csrf": "wrong-token", "admin_id": "editor", "password": PASSWORD,
    })
    assert rejected.status_code == 400
    assert client.get_cookie(SESSION_COOKIE) is None
    assert _token(rejected.text) == token
    assert client.post("/login", data={
        "csrf": token, "admin_id": "editor", "password": PASSWORD,
    }).status_code == 302


def test_login_page_names_the_clock_and_ignores_an_impossible_lock(monkeypatch, tmp_path):
    """A corrected clock must not leave the owner staring at a 43200-minute wait."""
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    state = settings.admin_root / "login_state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(
        json.dumps({"failures": 0, "locked_until": time.time() + 30 * 24 * 3600}),
        encoding="utf-8",
    )
    client = _client(settings)

    page = client.get("/login")
    assert page.status_code == 200
    assert "This machine's clock reads" in page.text
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", page.text)
    assert "was ignored rather than enforced" in page.text
    assert f"about {auth.lock_status(settings)['discarded'] // 3600} hours" in page.text
    assert "Too many failed attempts" not in page.text

    token = _token(page.text)
    assert client.post(
        "/login", data={"csrf": token, "admin_id": "editor", "password": PASSWORD}
    ).status_code == 302


def test_login_page_still_enforces_a_real_lockout(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    for _ in range(auth.MAX_FAILURES):
        client = _client(settings)
        client.post(
            "/login",
            data={
                "csrf": _token(client.get("/login").text),
                "admin_id": "editor",
                "password": "wrong wrong",
            },
        )
    page = client.get("/login")
    assert "Too many failed attempts" in page.text
    assert "was ignored rather than enforced" not in page.text
    assert (
        client.post(
            "/login",
            data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
        ).status_code
        == 401
    )


def test_a_damaged_credential_file_is_not_offered_the_destructive_fix(monkeypatch, tmp_path):
    """The page must not send the owner to `setup` when a file already exists.

    `setup` writes a new admin id and a new authenticator secret, and the old
    secret was printed once, at creation.
    """
    settings = _settings(monkeypatch, tmp_path)
    state = settings.admin_root / "admin.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text('{"admin_id": "editor", "password_hash": "sha1$ancient"}', encoding="utf-8")
    client = _client(settings)

    page = client.get("/login")
    assert page.status_code == 200
    assert "cannot be used" in page.text
    assert "Do not run setup" in page.text
    assert "No admin is configured yet" not in page.text
    assert "sha1$ancient" not in page.text
    # With no usable credential there is deliberately no form to submit, so an
    # attempt cannot even be made -- and nothing is counted against a password
    # the server could not read.
    assert 'name="csrf"' not in page.text
    refused = client.post(
        "/login", data={"csrf": "whatever", "admin_id": "editor", "password": PASSWORD}
    )
    assert refused.status_code == 400
    assert "cannot be used" in refused.text
    assert client.get_cookie(SESSION_COOKIE) is None
    assert not (settings.admin_root / "login_state.json").exists()


def test_login_dashboard_and_approve_route(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "Dashboard" in dashboard.text
    assert "Pending review" in dashboard.text

    cms = client.get("/cms")
    assert cms.status_code == 200
    assert "brf_evt_1" in cms.text
    token = _token(cms.text)

    blocked = client.post("/cms/brf_evt_1/approve", data={})
    assert blocked.status_code == 400

    approved = client.post("/cms/brf_evt_1/approve", data={"csrf": token})
    assert approved.status_code == 302

    repo = Repository(connect(settings.database_file))
    try:
        row = repo.get_brief("brf_evt_1")
        assert row["publish_status"] == "published"
        assert repo.list_pending() == []
    finally:
        repo.conn.close()
    assert (tmp_path / "exports" / "briefs" / "feed.xml").is_file()

    logout = client.post("/logout", data={"csrf": token})
    assert logout.status_code == 302
    assert client.get("/", follow_redirects=False).status_code == 302


def test_reject_route_deletes_the_brief(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)
    token = _token(client.get("/cms").text)

    response = client.post(
        "/cms/brf_evt_1/reject",
        data={"csrf": token, "reason": "test rejection"},
    )
    assert response.status_code == 302
    repo = Repository(connect(settings.database_file))
    try:
        assert repo.get_brief("brf_evt_1") is None
        status = repo.conn.execute(
            "SELECT status FROM events WHERE event_id='evt_1'"
        ).fetchone()[0]
        assert status == "rejected"
    finally:
        repo.conn.close()


def test_media_route_refuses_traversal_and_other_suffixes(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    assert client.get("/media/instagram/../../admin/admin.json").status_code == 404
    assert client.get("/media/instagram/brf_x/pack/images/missing.png").status_code == 404


def test_instagram_and_youtube_pages_render(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    instagram = client.get("/instagram")
    assert instagram.status_code == 200
    assert "Instagram agent" in instagram.text
    youtube = client.get("/youtube")
    assert youtube.status_code == 200
    assert "YouTube agent" in youtube.text
    log = client.get("/log")
    assert log.status_code == 200
    assert "login" in log.text


def test_instagram_detail_shows_per_image_technical_scores(
    monkeypatch, tmp_path
):
    import json

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = (
        settings.social_root / "instagram" / "brf_evt_1" / "20261108T120000Z"
    )
    (directory / "images").mkdir(parents=True)
    (directory / "images" / "01.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 10)
    (directory / "pack.json").write_text(
        json.dumps(
            {
                "pack_id": "brf_evt_1/20261108T120000Z",
                "brief_id": "brf_evt_1",
                "headline": "Court holds founder liable",
                "caption": "A factual caption.",
                "hashtags": ["#law"],
                "image_prompt": "A ledger on a desk.",
                "alt_text": "A ledger",
                "created_at": NOW,
                "status": "reviewed",
                "images": [
                    {
                        "name": "01.jpg",
                        "index": 1,
                        "width": 768,
                        "height": 768,
                        "bytes": 90000,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (directory / "review.json").write_text(
        json.dumps(
            {
                "scores": {
                    "relevance": 8,
                    "quality": 8,
                    "instagram_suitability": 8,
                },
                "average": 8.0,
                "problems": [],
                "verdict": "publish",
                "technical": {"summary": "1 image(s)", "score": 9},
                "per_image": {"01.jpg": {"score": 10, "notes": []}},
                "method": "text-and-metadata",
                "limitation": "DeepSeek-R1 cannot inspect pixels.",
                "model": "deepseek-r1:latest",
                "created_at": NOW,
            }
        ),
        encoding="utf-8",
    )

    client = _client(settings)
    _login(client)
    page = client.get("/instagram/brf_evt_1/20261108T120000Z")
    assert page.status_code == 200
    assert "tech 10/10" in page.text
    assert "Copy caption" in page.text
    assert "2 · images 1/4" in page.text
    assert "4 · image not chosen" in page.text


def test_youtube_detail_offers_copy_and_export(monkeypatch, tmp_path):
    import json

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = settings.social_root / "youtube" / "2026-W45"
    directory.mkdir(parents=True)
    (directory / "script.md").write_text("# script\n", encoding="utf-8")
    (directory / "pack.json").write_text(
        json.dumps(
            {
                "week": "2026-W45",
                "created_at": NOW,
                "prompt_version": "yt-v1",
                "model": "deepseek-r1:latest",
                "source_brief_ids": ["brf_evt_1"],
                "source_headlines": ["Court holds founder liable"],
                "status": "ready",
                "title_options": ["Court holds founder liable"],
                "hook": "A court held the founder liable.",
                "chapters": [
                    {"title": "The ruling", "talking_points": ["Liability"]}
                ],
                "outro": "The case continues.",
                "description": "A short explainer.",
                "tags": ["law", "insolvency"],
                "thumbnail_idea": "A ledger on a desk.",
            }
        ),
        encoding="utf-8",
    )

    client = _client(settings)
    _login(client)
    page = client.get("/youtube/2026-W45")
    assert page.status_code == 200
    assert "Copy description" in page.text
    assert "Copy outline" in page.text
    assert "Download script.md" in page.text
    assert "1 chapters" in page.text


def _make_instagram_pack(settings: Settings, *, chosen: bool = True):
    directory = settings.social_root / "instagram" / "brf_evt_1" / "20261108T120000Z"
    (directory / "images").mkdir(parents=True)
    (directory / "images" / "01.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 10)
    (directory / "pack.json").write_text(
        json.dumps(
            {
                "pack_id": "brf_evt_1/20261108T120000Z",
                "brief_id": "brf_evt_1",
                "headline": "Court holds founder liable",
                "caption": "A factual caption.",
                "hashtags": ["#law", "#India"],
                "image_prompt": "A ledger on a desk.",
                "alt_text": "A ledger",
                "created_at": NOW,
                "status": "reviewed",
                "images": [
                    {"name": "01.jpg", "index": 1, "width": 768, "height": 768, "bytes": 90000}
                ],
            }
        ),
        encoding="utf-8",
    )
    if chosen:
        (directory / "chosen.json").write_text(
            json.dumps(
                {
                    "pack_id": "brf_evt_1/20261108T120000Z",
                    "image": "01.jpg",
                    "path": str(directory / "images" / "01.jpg"),
                    "chosen_at": NOW,
                }
            ),
            encoding="utf-8",
        )
    return directory


def test_dashboard_shows_pending_banner_and_nav_badge(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)
    page = client.get("/")
    assert page.status_code == 200
    assert "waiting for review" in page.text
    assert "Review now" in page.text
    assert "nav-badge" in page.text
    assert "pending.txt" in page.text


def test_approve_refreshes_pending_notification(monkeypatch, tmp_path):
    from lexbrief import notifications

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    repo = Repository(connect(settings.database_file))
    try:
        notifications.write_pending_notification(settings, repo)
    finally:
        repo.conn.close()
    assert notifications.pending_path(settings).is_file()

    client = _client(settings)
    _login(client)
    token = _token(client.get("/cms").text)
    response = client.post("/cms/brf_evt_1/approve", data={"csrf": token})
    assert response.status_code == 302
    # Approving the only pending brief removes the nudge file.
    assert not notifications.pending_path(settings).exists()


def test_instagram_mark_posted_logs_and_tracks(monkeypatch, tmp_path):
    from lexbrief.actionlog import read_actions

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = _make_instagram_pack(settings)
    client = _client(settings)
    _login(client)
    token = _token(client.get("/instagram").text)

    response = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/posted", data={"csrf": token}
    )
    assert response.status_code == 302
    assert (directory / "posted.json").is_file()
    detail = client.get("/instagram/brf_evt_1/20261108T120000Z")
    assert "Marked posted by editor" in detail.text
    actions = read_actions(settings, limit=50)
    assert any(item["action"] == "instagram_posted" for item in actions)


def test_instagram_posted_requires_chosen_image(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = _make_instagram_pack(settings, chosen=False)
    client = _client(settings)
    _login(client)
    token = _token(client.get("/instagram").text)
    response = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/posted",
        data={"csrf": token},
        follow_redirects=True,
    )
    assert "choose an image" in response.text
    assert not (directory / "posted.json").exists()


def test_instagram_ready_and_open_folder(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = _make_instagram_pack(settings)
    client = _client(settings)
    _login(client)
    token = _token(client.get("/instagram").text)
    ready = directory / "ready"

    assert client.post("/instagram/brf_evt_1/20261108T120000Z/ready", data={}).status_code == 400
    assert not ready.exists(), "a tokenless press built the folder it was refused"
    assert not [r for r in read_actions(settings, limit=50) if r["action"] == "instagram_ready"]

    response = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/ready", data={"csrf": token}
    )
    assert response.status_code == 302
    assert (ready / "caption.txt").is_file()
    assert (ready / "hashtags.txt").read_text(encoding="utf-8").strip() == "#law #India"
    assert (ready / "post.jpg").is_file()
    assert (ready / "metadata.txt").is_file()
    row = _audit(settings, "instagram_ready")[0]
    assert row["actor"] == "editor" and row["status"] == "ok", row
    assert Path(row["detail"]).resolve() == ready.resolve(), row["detail"]

    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)
    response = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/open-folder", data={"csrf": token}
    )
    assert response.status_code == 302
    if sys.platform == "win32":
        assert opened and opened[0].endswith("ready")
    # Showing a folder is the one press here that changes nothing on disk, so the audit line is the whole
    # record of it -- which is why it names the exact folder the window was handed rather than the pack id.
    row = _audit(settings, "instagram_open")[0]
    assert row["actor"] == "editor" and row["status"] == "opened", row
    assert Path(row["detail"]).resolve() == ready.resolve(), row["detail"]
    if opened:
        assert Path(opened[0]).resolve() == ready.resolve(), "the record and the window disagree"


def test_youtube_ready_and_open_folder(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = settings.social_root / "youtube" / "2026-W45"
    directory.mkdir(parents=True)
    (directory / "pack.json").write_text(
        json.dumps(
            {
                "week": "2026-W45",
                "created_at": NOW,
                "prompt_version": "yt-v1",
                "model": "deepseek-r1:latest",
                "source_brief_ids": ["brf_evt_1"],
                "source_headlines": ["Court holds founder liable"],
                "status": "ready",
                "title_options": ["Title one", "Title two"],
                "hook": "A hook.",
                "chapters": [{"title": "C", "talking_points": ["p"]}],
                "outro": "An outro.",
                "description": "A description.",
                "tags": ["law", "india"],
                "thumbnail_idea": "A ledger.",
            }
        ),
        encoding="utf-8",
    )
    client = _client(settings)
    _login(client)
    token = _token(client.get("/youtube").text)

    response = client.post("/youtube/2026-W45/ready", data={"csrf": token})
    assert response.status_code == 302
    ready = directory / "ready"
    assert (ready / "script.md").is_file()
    assert (ready / "titles.txt").read_text(encoding="utf-8").strip().splitlines() == [
        "Title one",
        "Title two",
    ]
    assert (ready / "description.txt").is_file()
    assert (ready / "tags.txt").read_text(encoding="utf-8").strip() == "law, india"
    assert (ready / "thumbnail.txt").is_file()
    row = _audit(settings, "youtube_ready")[0]
    assert row["actor"] == "editor" and row["status"] == "ok", row
    assert row["pack"] == "2026-W45", "the record has to name the week it rebuilt"
    assert Path(row["detail"]).resolve() == ready.resolve(), row["detail"]

    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)
    response = client.post("/youtube/2026-W45/open-folder", data={"csrf": token})
    assert response.status_code == 302
    if sys.platform == "win32":
        assert opened and opened[0].endswith("ready")
    row = _audit(settings, "youtube_open")[0]
    assert row["actor"] == "editor" and row["status"] == "opened", row
    assert row["pack"] == "2026-W45" and Path(row["detail"]).resolve() == ready.resolve(), row


def _make_youtube_pack(settings: Settings, name: str, *, ready: bool = True):
    directory = settings.social_root / "youtube" / name
    directory.mkdir(parents=True)
    (directory / "pack.json").write_text(
        json.dumps(
            {
                "week": name,
                "pack_name": name,
                "created_at": NOW,
                "prompt_version": "yt-v1",
                "model": "deepseek-r1:latest",
                "source_brief_ids": ["brf_evt_1"],
                "source_headlines": ["Court holds founder liable"],
                "status": "ready",
                "title_options": ["Title one"],
                "hook": "A hook.",
                "chapters": [{"title": "C", "talking_points": ["p"]}],
                "outro": "An outro.",
                "description": "A description.",
                "tags": ["law"],
                "thumbnail_idea": "A ledger.",
            }
        ),
        encoding="utf-8",
    )
    if ready:
        (directory / "ready").mkdir()
        (directory / "ready" / "script.md").write_text("# Script\n", encoding="utf-8")
    return directory


def test_dashboard_morning_lists_instagram_and_youtube(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    # Ready, unposted Instagram pack -> should appear in the morning list.
    _make_instagram_pack(settings)
    # A posted Instagram pack -> must NOT appear as waiting to post.
    posted = settings.social_root / "instagram" / "brf_evt_1" / "20261108T130000Z"
    (posted / "images").mkdir(parents=True)
    (posted / "pack.json").write_text(
        json.dumps(
            {
                "pack_id": "brf_evt_1/20261108T130000Z",
                "brief_id": "brf_evt_1",
                "headline": "Already posted story",
                "caption": "Done.",
                "created_at": NOW,
                "status": "reviewed",
                "images": [],
            }
        ),
        encoding="utf-8",
    )
    (posted / "chosen.json").write_text(
        json.dumps({"image": "01.jpg", "chosen_at": NOW}), encoding="utf-8"
    )
    (posted / "posted.json").write_text(
        json.dumps({"pack_id": "brf_evt_1/20261108T130000Z", "posted_at": NOW}),
        encoding="utf-8",
    )
    # Ready YouTube pack appears; a pack without a ready folder does not.
    _make_youtube_pack(settings, "2026-W45", ready=True)
    _make_youtube_pack(settings, "2026-W44", ready=False)

    client = _client(settings)
    _login(client)
    page = client.get("/")
    assert page.status_code == 200
    assert "Instagram to post" in page.text
    assert "YouTube ready" in page.text
    assert "Recording and YouTube uploads are not tracked" in page.text
    assert "1 pack(s) need a ready-folder rebuild" in page.text
    # The unposted pack is listed with a quick open-folder form.
    assert "/instagram/brf_evt_1/20261108T120000Z/open-folder" in page.text
    assert "Court holds founder liable" in page.text
    # The posted pack is excluded from the morning list.
    assert "/instagram/brf_evt_1/20261108T130000Z/open-folder" not in page.text
    assert "Already posted story" not in page.text
    # The ready YouTube pack is listed; the not-ready one is not.
    assert "/youtube/2026-W45/open-folder" in page.text
    assert "/youtube/2026-W44/open-folder" not in page.text


def test_dashboard_low_ram_warning(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    monkeypatch.setattr(
        "lexbrief.admin.panel.system_memory",
        lambda: {
            "platform": "windows",
            "total_mb": 8192.0,
            "available_mb": 400.0,
            "used_percent": 95,
        },
    )
    page = client.get("/")
    assert page.status_code == 200
    assert "Low free RAM" in page.text
    assert "ram-banner" in page.text
    assert f"below {settings.min_free_ram_mb} MB floor" in page.text

    monkeypatch.setattr(
        "lexbrief.admin.panel.system_memory",
        lambda: {
            "platform": "windows",
            "total_mb": 8192.0,
            "available_mb": 6000.0,
            "used_percent": 25,
        },
    )
    page = client.get("/")
    assert page.status_code == 200
    assert "Low free RAM" not in page.text
    assert "ram-banner" not in page.text

    for available in (None, settings.min_free_ram_mb):
        monkeypatch.setattr(
            "lexbrief.admin.panel.system_memory",
            lambda: {"available_mb": available, "used_percent": None},
        )
        page = client.get("/")
        assert page.status_code == 200
        assert "Low free RAM" not in page.text


def test_dashboard_keeps_incomplete_packs_and_handles_damaged_choice(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    directory = _make_instagram_pack(settings, chosen=False)
    data = json.loads((directory / "pack.json").read_text(encoding="utf-8"))
    data["status"] = "image_failed"
    (directory / "pack.json").write_text(json.dumps(data), encoding="utf-8")
    # A partially written choice must not take down the morning dashboard.
    (directory / "chosen.json").write_text('{"image":', encoding="utf-8")
    client = _client(settings)
    _login(client)
    page = client.get("/")
    assert page.status_code == 200
    assert "0 ready · 1 need attention" in page.text
    assert "images failed" in page.text
    assert "/instagram/brf_evt_1/20261108T120000Z/open-folder" in page.text
    assert client.get("/instagram").status_code == 200

    (directory / "chosen.json").write_text('{"image": "01.jpg"}', encoding="utf-8")
    assert "rebuild folder" in client.get("/").text
    token = _token(page.text)
    client.post("/instagram/brf_evt_1/20261108T120000Z/ready", data={"csrf": token})
    assert "1 ready · 0 need attention" in client.get("/").text
    client.post("/instagram/brf_evt_1/20261108T120000Z/posted", data={"csrf": token})
    assert "No Instagram packs waiting to post" in client.get("/").text


def test_dashboard_last_run_backup_and_empty_states(monkeypatch, tmp_path):
    from lexbrief.backup import backup_database, last_backup

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)
    page = client.get("/")
    assert "No journalist run report yet" in page.text
    assert "backups run before approve/reject" in page.text
    assert "No YouTube packs ready to record" in page.text
    path = settings.reports_root / "journalist" / "latest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "status": "partial", "started_at": NOW,
        "finished_at": "2026-11-08T10:20:00+00:00", "exit_code": 2,
    }), encoding="utf-8")
    backup_database(settings, reason="test")
    backup = last_backup(settings)
    page = client.get("/")
    assert '<span class="badge warn">partial</span>' in page.text
    assert "2026-11-08T10:20:00+00:00" in page.text
    assert backup["name"] in page.text
    assert backup["modified_at"][:10] in page.text
    assert "UTC" in page.text
    path.write_text("broken", encoding="utf-8")
    assert "No journalist run report yet" in client.get("/").text


def test_dashboard_caps_quick_lists_but_counts_every_pack(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    monkeypatch.setattr("lexbrief.admin.panel.instagram.list_packs", lambda _: [
        {"pack_id": f"brief/stamp-{i}", "headline": f"Story {i}",
         "chosen": {"image": "01.jpg"}, "ready_exists": True}
        for i in range(11)
    ])
    monkeypatch.setattr("lexbrief.admin.panel.youtube.list_youtube_packs", lambda _: [
        {"pack_name": f"week-{i}", "ready_exists": True} for i in range(11)
    ])
    client = _client(settings)
    _login(client)
    page = client.get("/")
    assert page.status_code == 200
    assert page.text.count("Showing the newest 8 of 11") == 2
    assert page.text.count("/open-folder") == 16
    assert "11 ready · 0 need attention" in page.text


# -- pack folders that cannot be read ----------------------------------------


def test_a_pack_detail_page_redirects_instead_of_showing_a_500(monkeypatch, tmp_path):
    """A detail route reads its pack from disk, so the folder can go between the
    list page and the click. Before this handler it returned a 500 -- and a 500 was
    reachable without being logged in, since the error page itself is not guarded.
    """
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    gone = client.get("/youtube/2026-11-08", follow_redirects=False)
    assert gone.status_code == 302
    assert gone.headers["Location"].startswith("/youtube?msg=")
    assert "level=error" in gone.headers["Location"]
    landed = client.get(gone.headers["Location"])
    assert landed.status_code == 200
    assert "Cannot open that pack" in landed.text
    assert 'class="flash error"' in landed.text

    assert client.get(
        "/instagram/brf_evt_1/20261108T120000Z", follow_redirects=False
    ).headers["Location"].startswith("/instagram?msg=")


def test_a_junk_pack_is_still_unreachable_without_a_session(monkeypatch, tmp_path):
    """The old 500 leaked to an anonymous visitor; the new answer must not either."""
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    anonymous = client.get("/youtube/2026-11-08", follow_redirects=False)
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]
    assert "Cannot open that pack" not in anonymous.headers["Location"]


def test_a_pack_list_page_answers_a_damaged_read_with_404_not_a_redirect(monkeypatch, tmp_path):
    """The handler must not redirect a page to itself.

    A list page and the dashboard read every pack on disk, so ``home`` there is the current
    endpoint: redirecting would loop, and one half-deleted pack would make the panel
    unopenable. The same-endpoint branch answers plainly with a 404 instead.
    """
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    monkeypatch.setattr(
        "lexbrief.admin.panel.youtube.list_youtube_packs",
        lambda _: (_ for _ in ()).throw(SocialError("cannot read pack.json: boom")),
    )
    client = _client(settings)
    _login(client)

    response = client.get("/youtube", follow_redirects=False)
    assert response.status_code == 404
    assert "Cannot open that pack" in response.text
    assert "Location" not in response.headers


def test_the_dashboard_survives_a_pack_folder_it_cannot_list(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    monkeypatch.setattr(
        "lexbrief.admin.panel.instagram.list_packs",
        lambda *_, **__: (_ for _ in ()).throw(SocialError("cannot read .: is a directory")),
    )
    client = _client(settings)
    _login(client)
    assert client.get("/instagram").status_code == 404
    assert client.get("/").status_code == 404


# -- the flash query string ---------------------------------------------------


def test_a_query_level_cannot_name_a_style_the_page_does_not_know(monkeypatch, tmp_path):
    """``?level=`` used to be interpolated straight into ``class="flash {{ level }}"``.

    The query string is the only part of a flash a URL decides, so it is the one
    that needs the allow-list: an attacker-controlled class list is a CSS hook, and
    a typo'd level is a banner that renders as nothing.
    """
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    page = client.get('/instagram?msg=Saved&level=%22%20onclick%3Dalert(1)')
    assert page.status_code == 200
    assert 'class="flash ok"' in page.text
    assert "onclick" not in page.text
    assert "Saved" in page.text

    assert 'class="flash warn"' in client.get("/instagram?msg=Saved&level=WARN").text
    assert 'class="flash error"' in client.get("/instagram?msg=Saved&level=error").text
    assert 'class="flash ok"' in client.get("/instagram?msg=Saved&level=nonexistent").text
    assert 'class="flash ok"' in client.get("/instagram?msg=Saved&level=").text


def test_a_flash_message_is_cut_to_a_length_a_page_can_render(monkeypatch, tmp_path):
    from lexbrief.admin.panel import FLASH_MESSAGE_LIMIT

    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)

    page = client.get("/instagram?msg=" + "x" * (FLASH_MESSAGE_LIMIT + 500))
    shown = re.search(r'<div class="flash ok">([^<]*)</div>', page.text)
    assert shown is not None
    assert len(shown.group(1)) == FLASH_MESSAGE_LIMIT
    assert client.get("/instagram?msg=Saved&level=error").status_code == 200


# -- a replayed authenticator code -------------------------------------------


def test_a_replayed_code_is_explained_on_the_login_page(monkeypatch, tmp_path):
    """Both halves were right, so the page must not say "invalid credentials".

    A generic refusal sends the owner toward ``admin reset``, and the credential file
    holds the only copy of the TOTP secret.
    """
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", PASSWORD, totp_secret=secret)
    base = 1_700_000_000
    monkeypatch.setattr(auth.time, "time", lambda: float(base))
    client = _client(settings)

    def submit(value: str) -> int:
        page = client.get("/login")
        return client.post(
            "/login",
            data={"csrf": _token(page.text), "admin_id": "editor",
                  "password": PASSWORD, "totp": value},
        ).status_code

    code = auth.totp_code(secret)
    assert submit(code) == 302
    assert client.get("/").status_code == 200
    client.post("/logout", data={"csrf": _token(client.get("/cms").text)})
    assert client.get_cookie(SESSION_COOKIE) is None

    replay = client.post(
        "/login",
        data={"csrf": _token(client.get("/login").text), "admin_id": "editor",
              "password": PASSWORD, "totp": code},
    )
    assert replay.status_code == 401
    assert "already accepted" in replay.text
    assert "Invalid credentials" not in replay.text
    assert client.get_cookie(SESSION_COOKIE) is None
    # The replay cost nothing toward the lockout, and the next step still works.
    assert auth._load_state(settings)["failures"] == 0
    monkeypatch.setattr(auth.time, "time", lambda: float(base + auth.TOTP_STEP * 2))
    assert submit(auth.totp_code(secret)) == 302

    logged = client.get("/log").text
    assert "replayed" in logged, "the audit record distinguishes a replay from a wrong answer"
    assert "already accepted" in logged
    assert code not in logged and auth.totp_code(secret) not in logged

    statuses = [
        item["status"]
        for item in read_actions(settings, limit=20)
        if item["action"] == "login"
    ]
    # Newest first: the code worked, the replay was named as one, the next step opened the door.
    assert statuses[:3] == ["ok", "replayed", "ok"]
    assert "failed" not in statuses, "a replay is not a wrong password"


# -- #69g: the nine routes the audit found unpressed ------------------------------------
#
# ``.scratch/audit_panel_routes.py`` reads the route decorators out of ``panel.py`` and asks,
# for each rule, whether a test ever names that path. Nine answers were no, and all nine predate
# #69's sixteen presses: the dashboard's backup button, four Instagram pack controls, the two
# generate buttons, and YouTube's download and delete. They are closed here rather than left
# because six of them *write* -- a database copy, a ``chosen.json``, a pack folder, a job row --
# and a route no test presses is a control whose cost nobody has measured.
#
# Three shapes cover them. ``/backup``, ``choose`` and the two deletes finish inside the request,
# so their assertions are read off the file system and off the redirect. The generate, regenerate
# and review presses hand off to :class:`lexbrief.admin.jobs.JobManager`, so what is asserted is
# the *handoff*: the reply arrives while the stub is still parked on an event, and the work then
# reaches the job's own ``result``. Stubs stand in for those three module calls because the real
# bodies reach the model gateway and the graphics renderer -- 490 s of model and a RAM-gated card
# render buy nothing here, and #103's lesson is that a suite run must not depend on free memory.
# What a stub cannot fake is the row: the job, the flash, the file and the audit line are all the
# route's own work.


def _flash(reply) -> tuple[str, str]:
    """``(message, level)`` off the redirect a route answers with, without rendering the page."""
    query = parse_qs(urlparse(reply.headers["Location"]).query)
    return unquote((query.get("msg") or [""])[0]), (query.get("level") or [""])[0]


def _queue(client):
    """The panel's own :class:`~lexbrief.admin.jobs.JobManager`, reached the way a page does."""
    return client.application.extensions["lexbrief"]["jobs"]


def _finished(client, location: str, *, limit: int = 900):
    job = _queue(client).get(location.split("/jobs/")[-1])
    assert job is not None, "the panel redirected to a job that does not exist"
    for _ in range(limit):
        if not job.running:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job.id} never finished ({job.error or job.message})")


def _signed_in(settings: Settings):
    """A client with a session on a seeded database -- the shape every press below starts from."""
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    _login(client)
    return client


def _audit(settings: Settings, action: str, *, limit: int = 50) -> list[dict]:
    r"""Every audit record for ``action``, newest first, or a failure naming what the trail does hold.

    Four of the presses in this section change nothing a test can read back off disk -- two delete a
    folder that is then gone, two hand a folder to Explorer -- so for those the line in
    ``data\logs\actions.jsonl`` is the whole evidence that the press did what it claimed, and that it was
    a person who asked. :file:`.scratch/audit_panel_routes.py` counts a view as attributed when its body
    calls :func:`lexbrief.admin.panel.create_app`'s ``log`` closure; these are the tests that check the
    closure was called with the right words, and that a press which was refused wrote no line.
    """
    rows = [row for row in read_actions(settings, limit=limit) if row["action"] == action]
    if not rows:
        seen = sorted({str(row.get("action")) for row in read_actions(settings, limit=limit)})
        raise AssertionError(f"no {action!r} record; the trail holds {seen}")
    return rows


def test_healthz_answers_with_no_credentials_at_all(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    reply = client.get("/healthz")
    assert reply.status_code == 200
    assert reply.get_data(as_text=True) == "ok"
    assert reply.mimetype == "text/plain"
    assert client.get_cookie(SESSION_COOKIE) is None, "a liveness probe must not sign anyone in"
    # ``PUBLIC_ENDPOINTS`` is an allow-list of endpoint *names*, so the exemption is one deep:
    # the same unauthenticated client is still turned away from everything that can see data.
    assert client.get("/").status_code == 302
    assert client.get("/log").status_code == 302


def test_logout_ends_the_session_and_names_who_left(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _signed_in(settings)
    assert client.get("/").status_code == 200

    held = client.get_cookie(SESSION_COOKIE).value
    refused = client.post("/logout", data={})
    assert refused.status_code == 400, "logging out is a POST like any other write here"
    assert client.get_cookie(SESSION_COOKIE).value == held
    assert client.get("/").status_code == 200, "a tokenless logout left the door open"
    assert not [
        row for row in read_actions(settings, limit=20) if row["action"] == "logout"
    ], "the refused attempt logged nobody leaving"

    reply = client.post("/logout", data={"csrf": _token(client.get("/").text)})
    assert reply.status_code == 302
    assert reply.headers["Location"].endswith("/login")
    assert client.get("/").status_code == 302, "the cookie the browser still holds opens nothing"
    rows = [row for row in read_actions(settings, limit=20) if row["action"] == "logout"]
    assert rows and rows[0]["actor"] == "editor", "the audit trail says who ended the session"


def test_the_backup_button_writes_a_copy_the_card_can_read_back(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    settings.database_file.parent.mkdir(parents=True, exist_ok=True)
    Repository(connect(settings.database_file)).conn.close()
    client = _client(settings)
    _login(client)

    before = sorted(p.name for p in settings.backups_root.glob("lexbrief-*.db"))
    reply = client.post("/backup", data={"csrf": _token(client.get("/").text)})
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "ok" and message.startswith("Backup written: "), message
    name = message.split(": ", 1)[1]
    after = sorted(p.name for p in settings.backups_root.glob("lexbrief-*.db"))
    assert after == sorted([*before, name]), "the button promised a copy it did not add"
    assert (settings.backups_root / name).stat().st_size > 0
    # The reason line is what a morning screen prints and what a restore operator trusts, so it
    # carries the panel's actor rather than a bare "manual".
    assert (settings.backups_root / "last_backup.txt").read_text(
        encoding="utf-8"
    ).splitlines()[:2] == [name, "panel editor"]
    rows = [row for row in read_actions(settings, limit=20) if row["action"] == "backup"]
    assert rows and rows[0]["status"] == "ok" and rows[0]["detail"] == name

    # And the refusal shape: a tokenless press answers 400 before the view runs, so it cannot have
    # spent a rotation slot.
    assert client.post("/backup", data={}).status_code == 400
    assert sorted(p.name for p in settings.backups_root.glob("lexbrief-*.db")) == after


def test_an_instagram_generate_press_with_no_brief_chosen_queues_nothing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _signed_in(settings)
    token = _token(client.get("/instagram").text)
    queued = len(_queue(client).history(limit=50))

    for blank in ({"brief_id": ""}, {"brief_id": "   "}, {}):
        reply = client.post("/instagram/generate", data={"csrf": token, **blank})
        assert reply.status_code == 302
        message, level = _flash(reply)
        assert level == "error" and message == "Choose a published brief", message
        assert urlparse(reply.headers["Location"]).path == "/instagram"
    assert len(_queue(client).history(limit=50)) == queued, "an empty form queued a model job"


def test_instagram_and_youtube_generate_hand_the_work_to_the_queue(monkeypatch, tmp_path):
    from lexbrief.social import instagram, youtube

    settings = _settings(monkeypatch, tmp_path)
    client = _signed_in(settings)
    calls: list[tuple] = []
    entered = threading.Event()   # the stub has begun, so the job thread is live
    release = threading.Event()   # ...and is parked until the test says so

    def fake_pack(current_settings, repo, brief_id, *, images=True, on_progress=None, **kwargs):
        calls.append(("instagram", brief_id, images))
        entered.set()
        release.wait(5)
        return {"pack_id": f"{brief_id}/20261108T120000Z"}

    def fake_weekly(current_settings, repo, *, brief_ids=None, label=None, on_progress=None, **kwargs):
        calls.append(("youtube", tuple(brief_ids or ()), label))
        entered.set()
        release.wait(5)
        return {"pack_name": label or "2026-W45"}

    monkeypatch.setattr(instagram, "generate_pack", fake_pack)
    monkeypatch.setattr(youtube, "generate_weekly_pack", fake_weekly)

    began = time.perf_counter()
    instagram_reply = client.post(
        "/instagram/generate",
        data={"csrf": _token(client.get("/instagram").text), "brief_id": "brf_evt_1"},
    )
    took = time.perf_counter() - began
    assert instagram_reply.status_code == 302
    assert "/jobs/" in instagram_reply.headers["Location"]
    assert entered.wait(2), "the job thread never started"
    assert took < 1.0, f"the press waited {took:.2f} s for its own work to finish"

    # The second press arrives while the first is still parked, so it is the busy answer rather than a
    # queued job: one model call at a time is a rule the panel enforces across both buttons, not two
    # independent queues that happen to look busy.
    youtube_reply = client.post(
        "/youtube/generate",
        data={"csrf": _token(client.get("/youtube").text), "brief_id": "brf_evt_1", "label": "2026-W45"},
    )
    assert youtube_reply.status_code == 302
    assert "/jobs/" not in youtube_reply.headers["Location"]
    busy_message, busy_level = _flash(youtube_reply)
    assert busy_level == "error" and "still running" in busy_message, busy_message
    assert "one model job at a time" in busy_message
    assert urlparse(youtube_reply.headers["Location"]).path == "/youtube"

    release.set()
    job = _finished(client, instagram_reply.headers["Location"])
    assert job.status == "ok" and job.result == {"pack_id": "brf_evt_1/20261108T120000Z"}
    assert calls == [("instagram", "brf_evt_1", True)], calls
    assert job.title == "Instagram pack for brf_evt_1"
    screen = client.get(f"/jobs/{job.id}").text
    # The detail page names a job by its title, not its id -- the id lives in the URL and nowhere else --
    # so what the press has to prove is that it lands on a screen reporting the finish and handing over
    # the pack the job made.
    assert "Instagram pack for brf_evt_1" in screen
    assert 'href="/instagram/brf_evt_1/20261108T120000Z"' in screen
    assert 'class="badge ok">ok<' in screen
    assert client.get("/jobs/no_such_job").status_code == 404


def test_choosing_an_image_saves_it_and_an_unknown_name_is_refused(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    directory = _make_instagram_pack(settings, chosen=False)
    client = _signed_in(settings)
    token = _token(client.get("/instagram").text)

    reply = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/choose",
        data={"csrf": token, "image": "01.jpg"},
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "ok" and message == "Saved 01.jpg with the caption pack.", message
    assert urlparse(reply.headers["Location"]).path == "/instagram/brf_evt_1/20261108T120000Z"
    assert json.loads((directory / "chosen.json").read_text(encoding="utf-8"))["image"] == "01.jpg"
    assert (directory / "ready" / "post.jpg").is_file(), "the choice reaches the ready folder"

    # A name the pack does not hold is the module's refusal, not a filesystem guess, and the
    # stored choice survives it: the press that fails must not rewrite the one that worked.
    for bogus in ("99.jpg", "../../admin/admin.json", ""):
        refused = client.post(
            "/instagram/brf_evt_1/20261108T120000Z/choose",
            data={"csrf": token, "image": bogus},
        )
        assert refused.status_code == 302
        text, refused_level = _flash(refused)
        assert refused_level == "error" and text == "unknown image for this pack", (bogus, text)
    assert json.loads((directory / "chosen.json").read_text(encoding="utf-8"))["image"] == "01.jpg"

    # One line for one choice, and it says who made it and which card. The three refusals above raised
    # inside the module, before the record, which is the only reason the count is one: a trail full of
    # choices that were never saved would be worse than one that names nobody.
    rows = _audit(settings, "instagram_choose")
    assert len(rows) == 1, f"four presses wrote {len(rows)} choices"
    assert rows[0]["actor"] == "editor" and rows[0]["status"] == "ok", rows[0]
    assert rows[0]["brief_id"] == "brf_evt_1", rows[0]
    assert rows[0]["detail"] == "brf_evt_1/20261108T120000Z -> 01.jpg", rows[0]["detail"]


def test_deleting_a_pack_removes_the_folder_once_and_then_refuses(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    directory = _make_instagram_pack(settings)
    client = _signed_in(settings)
    token = _token(client.get("/instagram").text)

    held = client.post("/instagram/brf_evt_1/20261108T120000Z/delete", data={})
    assert held.status_code == 400
    assert directory.is_dir(), "a tokenless delete reached the folder"

    reply = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/delete", data={"csrf": token}
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "ok" and message == "Instagram pack deleted.", message
    assert not directory.exists()
    detail = client.get("/instagram/brf_evt_1/20261108T120000Z")
    assert detail.status_code == 302, "a deleted pack still rendered its detail page"
    assert "Cannot open that pack" in unquote(urlparse(detail.headers["Location"]).query or "")

    again = client.post(
        "/instagram/brf_evt_1/20261108T120000Z/delete", data={"csrf": token}
    )
    refused, refused_level = _flash(again)
    assert refused_level == "error" and refused == "pack does not exist", refused
    assert not (settings.social_root / "instagram" / "brf_evt_1").exists(), (
        "a second press deleted a folder it had already taken away"
    )
    # Two presses, one deletion, one record: the refusal returns before the line is written, so the trail
    # holds the person who removed generated work and does not claim a second removal. (#69g audit.)
    rows = _audit(settings, "instagram_delete")
    assert len(rows) == 1, f"three presses left {len(rows)} deletion records"
    assert rows[0]["actor"] == "editor" and rows[0]["status"] == "ok", rows[0]
    assert rows[0]["brief_id"] == "brf_evt_1", rows[0]
    assert rows[0]["detail"] == "brf_evt_1/20261108T120000Z", rows[0]["detail"]


def test_instagram_regenerate_and_review_are_queued_not_run_in_the_request(monkeypatch, tmp_path):
    from lexbrief.social import instagram

    settings = _settings(monkeypatch, tmp_path)
    _make_instagram_pack(settings)
    client = _signed_in(settings)
    token = _token(client.get("/instagram").text)
    seen: list[str] = []
    entered = threading.Event()
    release = threading.Event()

    def slow_regenerate(current_settings, pack_id, *, repo=None, on_progress=None, **kwargs):
        seen.append(f"regenerate {pack_id}")
        entered.set()
        release.wait(5)
        return {"pack_id": pack_id, "images": 1}

    def slow_review(current_settings, pack_id, **kwargs):
        seen.append(f"review {pack_id}")
        entered.set()
        release.wait(5)
        return {"issues": []}

    monkeypatch.setattr(instagram, "regenerate_images", slow_regenerate)
    monkeypatch.setattr(instagram, "review_pack", slow_review)

    for path, verb in (
        ("/instagram/brf_evt_1/20261108T120000Z/regenerate", "regenerate"),
        ("/instagram/brf_evt_1/20261108T120000Z/review", "review"),
    ):
        # Both bodies call the model, so both must answer before the work finishes. The press returns
        # while the stub is parked on its event, which is the claim; the wait afterwards is what makes
        # the arrival order a fact rather than a race.
        entered.clear()
        release.clear()
        began = time.perf_counter()
        reply = client.post(path, data={"csrf": token})
        took = time.perf_counter() - began
        assert reply.status_code == 302 and "/jobs/" in reply.headers["Location"], verb
        assert took < 1.0, f"{verb} blocked the request for {took:.2f} s"
        assert entered.wait(2), f"{verb} never reached its own job body"
        release.set()
        job = _finished(client, reply.headers["Location"])
        assert job.status == "ok", job.error
        assert job.kind == "instagram"

    assert sorted(seen) == ["regenerate brf_evt_1/20261108T120000Z", "review brf_evt_1/20261108T120000Z"]


def test_the_youtube_download_serves_the_script_and_refuses_without_one(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    ready = _make_youtube_pack(settings, "2026-W45", ready=True)
    (ready / "script.md").write_text("# Weekly script\n\nThe hook.\n", encoding="utf-8")
    bare = _make_youtube_pack(settings, "2026-W44", ready=False)
    assert not (bare / "script.md").exists()
    client = _signed_in(settings)

    reply = client.get("/youtube/2026-W45/download")
    assert reply.status_code == 200
    # The route never declares a mimetype, so werkzeug derives one from download_name --
    # ``mimetypes.guess_type(download_name)``, and when that answers None it sets
    # ``application/octet-stream`` (werkzeug/utils.py send_file). Measured on this box:
    # ``mimetypes.guess_type("lexbrief-youtube-2026-W45.md") == (None, None)``, so the
    # byte it serves is application/octet-stream. Markdown would be a text/* answer on a
    # machine whose registry knows .md, so the assertion covers both readings and refuses
    # the one that matters: an HTML error page served as if it were the script.
    assert reply.mimetype in {
        "application/octet-stream",
        "text/markdown",
        "text/plain",
    }, reply.mimetype
    disposition = reply.headers["Content-Disposition"]
    assert "attachment" in disposition and "lexbrief-youtube-2026-W45.md" in disposition
    assert "Weekly script" in reply.get_data(as_text=True)

    missing = client.get("/youtube/2026-W44/download")
    assert missing.status_code == 404, "a pack with no script on disk served something else"
    # A pack that was never filed is the social module's error, not a stack trace: the detail routes
    # answer 302 with the reason, and the download route -- which reads the same file -- must not be
    # the one exception that returns 500.
    assert client.get("/youtube/2026-W99/download").status_code in {302, 404}


def test_youtube_generate_queues_and_delete_takes_the_folder(monkeypatch, tmp_path):
    from lexbrief.social import youtube

    settings = _settings(monkeypatch, tmp_path)
    directory = _make_youtube_pack(settings, "2026-W45", ready=True)
    client = _signed_in(settings)
    token = _token(client.get("/youtube").text)
    calls: list[tuple] = []

    def fake_weekly(current_settings, repo, *, brief_ids=None, label=None, on_progress=None, **kwargs):
        calls.append((tuple(brief_ids or ()), label))
        return {"pack_name": "2026-W46"}

    monkeypatch.setattr(youtube, "generate_weekly_pack", fake_weekly)
    reply = client.post(
        "/youtube/generate", data={"csrf": token, "brief_id": ["brf_evt_1", "brf_evt_2"]}
    )
    assert reply.status_code == 302 and "/jobs/" in reply.headers["Location"]
    job = _finished(client, reply.headers["Location"])
    assert job.status == "ok" and job.result == {"pack_name": "2026-W46"}
    assert calls == [(("brf_evt_1", "brf_evt_2"), None)], calls
    assert job.title == "YouTube weekly pack"

    gone = client.post("/youtube/2026-W45/delete", data={"csrf": token})
    assert gone.status_code == 302
    message, level = _flash(gone)
    assert level == "ok" and message == "YouTube pack deleted.", message
    assert not directory.exists()

    again = client.post("/youtube/2026-W45/delete", data={"csrf": token})
    refused, refused_level = _flash(again)
    assert refused_level == "error" and refused == "pack does not exist", refused

    # The week the pack belonged to is in the record, because that is the only name the folder ever had,
    # and the refused second press leaves no line behind. (#69g audit; see ``instagram_delete`` above.)
    rows = _audit(settings, "youtube_delete")
    assert len(rows) == 1, f"two presses left {len(rows)} deletion records"
    assert rows[0]["actor"] == "editor" and rows[0]["status"] == "ok", rows[0]
    assert rows[0]["detail"] == "2026-W45", rows[0]["detail"]
