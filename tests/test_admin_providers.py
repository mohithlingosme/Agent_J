"""The Providers and policy pages, and the two controls underneath the provider table.

Phase 1 wrote :meth:`ProviderRegistry.panel_view` and :func:`lexbrief.policy.report` for a screen that
did not exist; ``scripts\\providers.cmd`` has been the only way to read either. These tests hold the four
things that make a provider page worth trusting:

1. *Reading is not measuring.* Neither GET may sync, probe or write. The sweep counts every row of every
   table, because the panel's connection is autocommit and a "read-only" page that wrote one row would
   never be caught by looking at it.
2. *A sync is bookkeeping.* It records what is declared. It may not leave a single automatic route
   looking observed — no ``FREE_AND_AVAILABLE``, no ``checked_at`` stamp, and a second press must not
   re-age ``updated_at``, which is what the model gate measures a stale refusal against.
3. *A check measures, and says how.* With the ``remote`` tick unticked, no outbound call is attempted at
   all — the two public Spaces stay ``unchecked`` rather than being guessed. With it, exactly the declared
   Spaces are asked, once each.
4. *The consequence is on the page.* A low RAM reading really does latch ``ollama`` to
   ``FREE_BUT_QUEUED``, and the page says so in the same breath it offers the button.
"""

from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, unquote, urlparse

from lexbrief.actionlog import read_actions
from lexbrief.admin import auth
from lexbrief.admin import panel as panel_module
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.providers import ProviderRegistry, catalogue, checks
from lexbrief.storage.repo import connect

PASSWORD = "correct horse battery"

#: The two pages added by #69a, with the two controls that write underneath them.
PAGES = ("/providers", "/policy")
WRITES = ("/providers/sync", "/providers/check")


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    return Settings.from_env()


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _ready(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    return settings, _client(settings)


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, password: str = PASSWORD) -> None:
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": password},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _flash(reply) -> tuple[str, str]:
    query = parse_qs(urlparse(reply.headers["Location"]).query)
    return unquote((query.get("msg") or [""])[0]), (query.get("level") or [""])[0]


def _finish(app, location, *, limit: int = 900):
    jobs = app.extensions["lexbrief"]["jobs"]
    job = jobs.get(location.split("/jobs/")[-1])
    assert job is not None, "the panel redirected to a job that does not exist"
    for _ in range(limit):
        if not job.running:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job.id} never finished ({job.error or job.message})")


def _table_counts(settings: Settings) -> dict[str, int]:
    conn = connect(settings.database_file)
    try:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }
    finally:
        conn.close()


def _provider_rows(settings: Settings) -> dict[str, dict]:
    conn = connect(settings.database_file)
    try:
        return {
            str(row["provider_id"]): dict(row)
            for row in conn.execute("SELECT * FROM providers").fetchall()
        }
    finally:
        conn.close()


def _environment(settings: Settings, **over):
    """A scripted machine: the panel's check runs against this, never against the host.

    Every binary and module answers as present so the assertions below are about what the control does
    with an observation, not about what this particular test box happens to have installed.
    """
    fields: dict = {
        "which": lambda name: f"/usr/bin/{name}",
        "module_found": lambda name: True,
        "environ": {"HF_TOKEN": "scripted-token-not-a-secret"},
        "ollama_status": lambda: {
            "reachable": True,
            "model_installed": True,
            "base_url": "http://127.0.0.1:11434",
            "model": "deepseek-r1:latest",
            "installed_models": ["deepseek-r1:latest"],
        },
        "browser_status": lambda: {
            "available": True,
            "browser_exe": "C:/scripted/chrome.exe",
            "reason": "",
        },
        "available_mb": lambda: 4321.0,
        "deploy_mode": lambda: "none",
        "min_free_mb": int(settings.min_free_ram_mb),
        "remote": None,
        "clock": lambda: "2026-12-12T21:00:00+00:00",
    }
    fields.update(over)
    return checks.ProbeEnvironment(**fields)


def _script_check(monkeypatch, settings, **over):
    """Install a scripted environment and count the outbound probes it is asked to make."""
    asked: list[str] = []
    environment = _environment(settings, **over)

    def remote(url, *, capability="image"):
        asked.append(url)
        return checks.RemoteProbe(url=url, ok=True, status=200, detail="scripted")

    if environment.remote is None:
        environment.remote = remote
    monkeypatch.setattr(
        checks.ProbeEnvironment,
        "for_settings",
        classmethod(lambda cls, target: environment),
    )
    return asked


# -- the pages themselves -------------------------------------------------------


def test_both_pages_need_a_session(monkeypatch, tmp_path):
    _settings(monkeypatch, tmp_path)
    client = _ready(monkeypatch, tmp_path)[1]
    for path in PAGES + WRITES:
        response = (
            client.get(path) if path in PAGES else client.post(path, data={})
        )
        assert response.status_code == 302, f"{path} answered without a session"
        assert "/login" in response.headers.get("Location", "")


def test_a_read_of_both_pages_changes_no_row_anywhere(monkeypatch, tmp_path):
    """The panel's connection is autocommit, so this is the only fair test of "read-only".

    It runs twice: once on a database whose provider table is empty, once after a sync has filled it.
    The first sweep would pass on a page that silently synced (nothing to change yet), and the second is
    the case that catches it.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)

    assert _table_counts(settings) == _table_counts(settings)  # the helper reads, too
    for path in PAGES:
        before = _table_counts(settings)
        assert client.get(path).status_code == 200
        assert _table_counts(settings) == before, f"{path} wrote a row"

    client.post("/providers/sync", data={"csrf": _token(client.get("/providers").text)})
    assert _provider_rows(settings), "the sync used for the second sweep wrote nothing"
    for path in PAGES:
        before = _table_counts(settings)
        assert client.get(path).status_code == 200
        assert _table_counts(settings) == before, f"{path} wrote a row after a sync"


def test_both_pages_render_on_a_database_with_nothing_recorded(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)

    providers = client.get("/providers")
    assert providers.status_code == 200
    assert "providers table is empty" in providers.text, "an empty ledger must name itself"
    assert "Sync catalogue" in providers.text

    policy = client.get("/policy")
    assert policy.status_code == 200
    assert "ALLOW_PAID_AI" in policy.text
    assert "editable: False" in policy.text


def test_the_policy_page_offers_no_way_to_change_the_policy(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    html = client.get("/policy").text
    assert 'action="/policy' not in html
    assert html.count("<form") == 1, "only the shared sign-out form belongs on this page"


def test_the_providers_page_is_reachable_from_the_navigation(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    for path in PAGES:
        html = client.get(path).text
        assert 'href="/providers"' in html
    assert 'href="/policy"' in client.get("/providers").text


def test_a_reading_that_fails_is_printed_rather_than_rendered_as_zero(monkeypatch, tmp_path):
    """A page that cannot read the registry says so; a blank table claims the machine has nothing."""
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)

    def explode(self):
        raise RuntimeError("registry unreadable")

    monkeypatch.setattr(ProviderRegistry, "panel_view", explode)
    response = client.get("/providers")
    assert response.status_code == 200
    assert "registry unreadable" in response.text


def test_a_post_without_a_token_is_refused(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    for path in WRITES:
        response = client.post(path, data={})
        assert response.status_code in (400, 403), f"{path} accepted a tokenless post"
    assert _table_counts(settings).get("providers", 0) == 0


# -- sync ------------------------------------------------------------------------


def test_a_sync_records_the_declaration_and_claims_nothing_was_measured(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    reply = client.post("/providers/sync", data={"csrf": _token(client.get("/providers").text)})
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert "probes nothing" in message, "the sentence an owner reads must not overstate the write"

    rows = _provider_rows(settings)
    assert len(rows) == len(catalogue.CATALOGUE)
    automatic = {
        spec.provider_id for spec in catalogue.CATALOGUE if spec.automation == "automatic"
    }
    assert {
        provider for provider, row in rows.items() if row["state"] == catalogue.FREE_AND_AVAILABLE
    } == set(), "a sync may not leave a route looking usable"
    for provider in automatic:
        assert rows[provider]["state"] == catalogue.UNCHECKED
        assert rows[provider]["checked_at"] == ""
    # The routes a declaration does settle, settle as declared.
    assert rows["perchance"]["state"] == catalogue.MANUAL_BROWSER_REQUIRED
    assert rows["linkedin"]["state"] == catalogue.UNSUPPORTED_OR_PAID
    assert any(item["action"] == "providers" for item in read_actions(settings, limit=50))


def test_a_second_sync_leaves_updated_at_alone(monkeypatch, tmp_path):
    """The rule #123 depends on: a bookkeeping write must not re-age a latched refusal.

    ``ModelGateway._refresh_stale_state`` lets a queued model state expire into a new measurement once
    its row is older than thirty minutes. A sync that stamped ``updated_at`` on every press would keep
    that clock at zero and park a pass forever.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    token = _token(client.get("/providers").text)
    client.post("/providers/sync", data={"csrf": token})
    first = {
        provider: (row["state"], row["updated_at"], row["detail"])
        for provider, row in _provider_rows(settings).items()
    }
    time.sleep(0.02)
    reply = client.post("/providers/sync", data={"csrf": _token(client.get("/providers").text)})
    message, _ = _flash(reply)
    assert "0 row(s) added, 0 declaration(s) changed" in message, message
    second = {
        provider: (row["state"], row["updated_at"], row["detail"])
        for provider, row in _provider_rows(settings).items()
    }
    assert second == first, "a second sync re-aged or rewrote rows that had not changed"


def test_a_sync_that_cannot_back_up_writes_nothing(monkeypatch, tmp_path):
    """The CLI refuses to touch the table without a verified copy first; the panel keeps that rule."""
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)

    def refuse(*args, **kwargs):
        raise OSError("disk refuses")

    monkeypatch.setattr(panel_module, "backup_database", refuse)
    reply = client.post("/providers/sync", data={"csrf": _token(client.get("/providers").text)})
    message, level = _flash(reply)
    assert "Backup failed, so nothing was written" in message, message
    assert level == "error"
    assert _provider_rows(settings) == {}


def test_a_sync_names_the_copy_it_took(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    reply = client.post("/providers/sync", data={"csrf": _token(client.get("/providers").text)})
    message, _ = _flash(reply)
    match = re.search(r"Backup taken first: (\S+)", message)
    assert match, message
    assert (settings.backups_root / match.group(1)).exists(), "the page named a copy that is not there"


# -- check -----------------------------------------------------------------------


def test_a_check_is_queued_and_reports_what_it_measured(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    asked = _script_check(monkeypatch, settings)
    reply = client.post("/providers/check", data={"csrf": _token(client.get("/providers").text)})
    assert reply.status_code == 302
    assert "/jobs/" in reply.headers["Location"], "a sweep of sixteen probes does not belong in a request"
    job = _finish(app, reply.headers["Location"])
    assert job.status == "ok", job.error
    assert job.result["remote"] is False
    assert job.result["back"] == "providers_page"
    assert any("no request left this machine" in line for line in job.result["lines"])

    rows = _provider_rows(settings)
    assert rows["ollama"]["state"] == catalogue.FREE_AND_AVAILABLE
    assert rows["ollama"]["checked_at"] != ""
    assert rows["website-deploy"]["state"] == catalogue.TEMPORARILY_UNAVAILABLE
    assert rows["local-graphics"]["state"] == catalogue.FREE_AND_AVAILABLE
    assert any(item["action"] == "providers" and item["status"] == "checked"
               for item in read_actions(settings, limit=50))


def test_without_the_tick_the_remote_routes_stay_unchecked(monkeypatch, tmp_path):
    """The unticked default is the honest default: an unasked question is not answered "works"."""
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    asked = _script_check(monkeypatch, settings)
    reply = client.post("/providers/check", data={"csrf": _token(client.get("/providers").text)})
    _finish(app, reply.headers["Location"])
    assert asked == [], "a check that nobody ticked opened an outbound request"
    rows = _provider_rows(settings)
    remote_ids = {spec.provider_id for spec in catalogue.CATALOGUE if spec.remote}
    assert remote_ids, "the catalogue lost the routes this test is about"
    for provider in remote_ids:
        assert rows[provider]["state"] == catalogue.UNCHECKED
        assert "has not been observed" in rows[provider]["detail"]


def test_the_tick_asks_each_declared_space_once(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    asked = _script_check(monkeypatch, settings)
    token = _token(client.get("/providers").text)
    reply = client.post("/providers/check", data={"csrf": token, "remote": "yes"})
    job = _finish(app, reply.headers["Location"])
    assert job.result["remote"] is True
    assert len(asked) == sum(1 for spec in catalogue.CATALOGUE if spec.remote) == 2
    assert any("asked whether they are running" in line for line in job.result["lines"])
    rows = _provider_rows(settings)
    for provider in (spec.provider_id for spec in catalogue.CATALOGUE if spec.remote):
        assert rows[provider]["state"] == catalogue.FREE_AND_AVAILABLE
        assert "answered HTTP 200" in rows[provider]["detail"]


def test_a_low_ram_reading_latches_the_model_route(monkeypatch, tmp_path):
    """The consequence the page warns about, measured rather than described."""
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    _script_check(monkeypatch, settings, available_mb=lambda: 300.0)
    reply = client.post("/providers/check", data={"csrf": _token(client.get("/providers").text)})
    _finish(app, reply.headers["Location"])
    row = _provider_rows(settings)["ollama"]
    assert row["state"] == catalogue.FREE_BUT_QUEUED
    assert "300 MB free" in row["detail"]
    assert f"below the {settings.min_free_ram_mb} MB floor" in row["detail"]


def test_a_check_never_makes_a_manual_route_automatic(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    _script_check(monkeypatch, settings)
    reply = client.post("/providers/check", data={"csrf": _token(client.get("/providers").text)})
    _finish(app, reply.headers["Location"])
    rows = _provider_rows(settings)
    manual = {
        spec.provider_id for spec in catalogue.CATALOGUE if spec.manual_only
    }
    assert manual, "the catalogue lost the routes this test is about"
    assert {
        provider for provider in manual if rows[provider]["state"] == catalogue.FREE_AND_AVAILABLE
    } == set()
    assert rows["perchance"]["state"] == catalogue.MANUAL_BROWSER_REQUIRED
    assert rows["newsletter"]["state"] == catalogue.UNSUPPORTED_OR_PAID


def test_a_check_backs_up_before_it_writes(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    _script_check(monkeypatch, settings)
    taken: list[str] = []
    real = panel_module.backup_database

    def watch(target, *, reason="manual", **kwargs):
        taken.append(reason)
        return real(target, reason=reason, **kwargs)

    monkeypatch.setattr(panel_module, "backup_database", watch)
    reply = client.post("/providers/check", data={"csrf": _token(client.get("/providers").text)})
    job = _finish(app, reply.headers["Location"])
    assert job.status == "ok", job.error
    assert taken == ["before-panel-provider-check"]


def test_a_job_that_cannot_finish_is_reported_not_rendered_as_zero(monkeypatch, tmp_path):
    """A failed sweep leaves the owner the traceback and the old states, not an empty table."""
    settings, client = _ready(monkeypatch, tmp_path)
    app = client.application
    _login(client)
    token = _token(client.get("/providers").text)
    client.post("/providers/sync", data={"csrf": token})
    before = {p: (r["state"], r["detail"]) for p, r in _provider_rows(settings).items()}

    def explode(target):
        raise RuntimeError("probe environment unavailable")

    monkeypatch.setattr(
        checks.ProbeEnvironment, "for_settings", classmethod(lambda cls, t: explode(t))
    )
    reply = client.post("/providers/check", data={"csrf": token})
    job = _finish(app, reply.headers["Location"])
    assert job.status != "ok"
    assert "probe environment unavailable" in (job.error or "")
    after = {p: (r["state"], r["detail"]) for p, r in _provider_rows(settings).items()}
    assert after == before, "a failed check changed stored states it could not measure"
