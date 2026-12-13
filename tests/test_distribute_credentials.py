"""Tests for :mod:`lexbrief.distribute.credentials` — what a channel needs, said as presence.

The module makes seven promises. Each one is what an owner actually reads, so each is tested as a
statement about output rather than about internal branching:

1. **Nothing that reports configuration contains a credential value.** Findings, ``describe``,
   ``render_markdown``, ``status_block`` and ``audit`` are all dumped as JSON and searched for the
   tokens that were deliberately placed in the environment. One substring match fails the suite.
2. **Absence is never readiness.** A channel with an unmet requirement reports ``ready`` False, and
   a requirement nobody probed is absent rather than assumed.
3. **A deliberate choice is not a missing credential.** ``LEXBRIEF_DEPLOY_MODE=none`` and the
   pre-existing git/netlify/custom route are both reported as themselves, so a half-configured
   Cloudflare setup does not tell the owner to go configure something they already have.
4. **Only one of several alternative routes needs to hold**, and when none does the report names the
   route the owner's own settings already point at rather than the shortest one.
5. **A manual channel is fully described and never automatic.** LinkedIn has no credential to set;
   it must still print the step the owner takes, and ``can_act`` must stay False for it.
6. **A requirement kind with no observer is reported as a bug**, not silently counted as satisfied.
7. **Only :func:`value` returns a secret**, only at the moment of use, and a stored authorisation
   refuses to be read through it.

Plus the plumbing the adapters depend on: the token store's path cannot be steered outside the
gitignored admin directory, writes are atomic and refuse an empty payload, and the wrangler command
is the vendor's documented form or nothing at all.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import credentials, store
from lexbrief.distribute.store import DistributionError

CF_TOKEN = "cft_9931zz_long_cloudflare_api_token_value"
CF_ACCOUNT = "acct_4412_zero_one_two"
IG_TOKEN = "IGQVJx_long_lived_graph_bearer_token"
CLIENT_SECRET = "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e"
REFRESH = "1//0abcdefGHIJKrefresh-token-value"
SITE_ORIGIN = "https://mohiths-brief.pages.dev"
SECRETS = (CF_TOKEN, CF_ACCOUNT, IG_TOKEN, CLIENT_SECRET, REFRESH)


@pytest.fixture()
def conn():
    from lexbrief.storage.repo import connect

    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    """A data root in a temporary directory, the way ``from_env`` builds one."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def no_binaries(monkeypatch):
    """Whether the machine happens to have Node must not decide whether a test passes."""
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    return {}


@pytest.fixture()
def with_wrangler(monkeypatch):
    found = {"wrangler": "C:\\node\\wrangler.cmd"}

    def fake_which(name: str) -> str:
        return found.get(name, "")

    monkeypatch.setattr(credentials, "_which", fake_which)
    return found


def client_file(path: Path, *, wrapper: str = "installed") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                wrapper: {
                    "client_id": "1234-abc.apps.googleusercontent.com",
                    "client_secret": CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost:8790/callback", "http://127.0.0.1:8790/"],
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def full_env(**extra: str) -> dict[str, str]:
    env = {
        "CLOUDFLARE_API_TOKEN": CF_TOKEN,
        "CLOUDFLARE_ACCOUNT_ID": CF_ACCOUNT,
        "LEXBRIEF_IG_ACCESS_TOKEN": IG_TOKEN,
        "LEXBRIEF_IG_USER_ID": "1784140000000001",
        "LEXBRIEF_PUBLIC_BASE_URL": SITE_ORIGIN,
        "LEXBRIEF_DEPLOY_MODE": "cloudflare",
    }
    env.update(extra)
    return env


# ------------------------------------------------------------------- the declarations themselves


def test_every_platform_declares_what_it_needs():
    """An undeclared channel would report "configured" while being unable to do anything."""
    assert set(credentials.REQUIREMENTS) == set(store.PLATFORMS)


def test_every_requirement_kind_has_an_observer():
    """The loop in ``check`` falls back to a stated bug; the fallback must be unreachable."""
    kinds = {
        requirement.kind
        for group in credentials.REQUIREMENTS.values()
        for requirement in group
    }
    assert kinds <= set(credentials._OBSERVERS), sorted(kinds - set(credentials._OBSERVERS))


def test_every_requirement_lets_an_owner_act_on_it():
    """A failure with no instruction is a dead end, so each row must carry its own next step."""
    for group in credentials.REQUIREMENTS.values():
        for requirement in group:
            assert requirement.label, requirement.key
            assert requirement.why, requirement.key
            assert requirement.setup.strip(), f"{requirement.key} tells the owner nothing to do"


def test_an_unsupported_platform_is_refused_rather_than_guessed():
    with pytest.raises(DistributionError) as raised:
        credentials.check("tiktok")
    assert raised.value.kind == "unknown_platform"


def test_an_uninstrumented_kind_reports_itself_as_a_bug(monkeypatch, no_binaries):
    """A new requirement kind without an observer must fail loudly, not read as satisfied."""
    requirement = credentials.Requirement(
        "odd", "no_such_kind", "x", "A strange row", "why", "do the thing"
    )
    monkeypatch.setitem(credentials.REQUIREMENTS, "rss", (requirement,))
    readiness = credentials.check("rss")
    finding = readiness.findings[0]
    assert finding.present is False
    assert "no observer" in finding.detail
    assert readiness.ready is False


# ---------------------------------------------------------------------------- presence, not value


def test_unset_variables_are_absent_and_say_only_that(no_binaries):
    readiness = credentials.check("website", environ={})
    token = next(f for f in readiness.findings if f.key == credentials.CF_TOKEN_ENV)
    assert token.present is False
    assert token.detail == "not set"
    assert "set in the environment" not in json.dumps(readiness.as_dict())


def test_a_set_secret_reports_presence_and_not_length(no_binaries):
    """Length would still leak something about a secret, so it is not read into the finding."""
    readiness = credentials.check("website", environ=full_env())
    token = next(f for f in readiness.findings if f.key == credentials.CF_TOKEN_ENV)
    assert token.present is True
    assert token.detail == "set in the environment"
    assert str(len(CF_TOKEN)) not in token.detail


def test_no_report_of_any_channel_leaks_a_credential_value(conn, settings, with_wrangler):
    """The load-bearing test: every reporting path, dumped, with the known values searched for."""
    env = full_env()
    status = credentials.status_block(settings=settings, environ=env, conn=conn)
    dumps = {
        "website": credentials.check("website", settings=settings, environ=env).as_dict(),
        "youtube": credentials.check("youtube", settings=settings, environ=env).as_dict(),
        "instagram": credentials.check("instagram", settings=settings, environ=env).as_dict(),
        "status": status,
    }
    for name, values in dumps.items():
        blob = json.dumps(values, default=str)
        for secret in SECRETS:
            assert secret not in blob, f"{name} printed a credential value"
    lines = []
    for readiness in status["channels"]:
        lines.extend(credentials.describe(readiness))
    lines.extend(credentials.render_markdown(status))
    for line in lines:
        for secret in SECRETS:
            assert secret not in line, line


def test_an_authorised_account_still_leaks_nothing(conn, settings, with_wrangler, monkeypatch):
    """The youtube channel is the one that reads files; its findings name keys, never values."""
    path = client_file(settings.admin_root.parent / "client.json")
    env = {"LEXBRIEF_YT_CREDENTIALS": str(path)}
    credentials.save_tokens(
        settings,
        "youtube",
        {"refresh_token": REFRESH, "access_token": "ya29.access", "scopes": ["youtube.upload"]},
    )
    readiness = credentials.check("youtube", settings=settings, environ=env)
    blob = json.dumps(readiness.as_dict(), default=str)
    assert [f.present for f in readiness.findings] == [True, True]
    assert "client_secret" in blob  # the key name is the shape, and shape is safe to print
    for secret in (REFRESH, CLIENT_SECRET, "ya29.access"):
        assert secret not in blob, "the presence report read a value"
    assert "values never read into a report" in readiness.findings[1].detail


def test_the_site_origin_is_not_treated_as_a_secret(no_binaries):
    """Masking the public URL would destroy the report while protecting nothing."""
    values = credentials.secret_values(environ=full_env())
    assert SITE_ORIGIN not in values


# ------------------------------------------------------------------------------- the client file


def test_client_file_shapes_each_get_its_own_answer(settings, tmp_path):
    missing_path = str(tmp_path / "nowhere.json")
    cases = [
        ({}, "not set"),
        ({"LEXBRIEF_YT_CREDENTIALS": missing_path}, "does not exist at the configured path"),
    ]
    for env, needle in cases:
        finding = credentials.check("youtube", settings=settings, environ=env).findings[0]
        assert finding.present is False
        assert needle in finding.detail

    directory = tmp_path / "adir"
    directory.mkdir()
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0],
        {"LEXBRIEF_YT_CREDENTIALS": str(directory)},
    )
    assert finding.present is False and "is not a file" in finding.detail

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0], {"LEXBRIEF_YT_CREDENTIALS": str(broken)}
    )
    assert "could not be read as JSON" in finding.detail

    scalar = tmp_path / "scalar.json"
    scalar.write_text("[1, 2]", encoding="utf-8")
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0], {"LEXBRIEF_YT_CREDENTIALS": str(scalar)}
    )
    assert "is not a JSON object" in finding.detail

    wrong_shape = tmp_path / "wrong.json"
    wrong_shape.write_text(json.dumps({"other": {"client_id": "x"}}), encoding="utf-8")
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0], {"LEXBRIEF_YT_CREDENTIALS": str(wrong_shape)}
    )
    assert "no 'installed' or 'web' wrapper" in finding.detail

    keyless = tmp_path / "keyless.json"
    keyless.write_text(json.dumps({"installed": {"client_id": "only-an-id"}}), encoding="utf-8")
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0], {"LEXBRIEF_YT_CREDENTIALS": str(keyless)}
    )
    assert "missing" in finding.detail and "client_secret" in finding.detail


def test_a_good_client_file_describes_its_shape(tmp_path, settings):
    path = client_file(tmp_path / "client.json")
    finding = credentials._client_file(
        credentials.REQUIREMENTS["youtube"][0], {"LEXBRIEF_YT_CREDENTIALS": str(path)}
    )
    assert finding.present is True
    assert "(installed)" in finding.detail
    assert "client_id, client_secret, auth_uri, token_uri, redirect_uris" in finding.detail
    assert "2 redirect uri(s)" in finding.detail
    assert CLIENT_SECRET not in finding.detail


def test_client_credentials_falls_back_through_the_wrappers(tmp_path):
    assert credentials.client_credentials(environ={}) == {}
    assert credentials.client_credentials(environ={"LEXBRIEF_YT_CREDENTIALS": "/no/such.json"}) == {}
    junk = tmp_path / "junk.json"
    junk.write_text("{oops", encoding="utf-8")
    assert credentials.client_credentials(environ={"LEXBRIEF_YT_CREDENTIALS": str(junk)}) == {}
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps([1]), encoding="utf-8")
    assert credentials.client_credentials(environ={"LEXBRIEF_YT_CREDENTIALS": str(wrong)}) == {}
    path = client_file(tmp_path / "web.json", wrapper="web")
    data = credentials.client_credentials(environ={"LEXBRIEF_YT_CREDENTIALS": str(path)})
    assert data["_wrapper"] == "web"
    assert data["client_id"].endswith("googleusercontent.com")


def test_token_endpoint_prefers_what_the_file_declares(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(
        json.dumps({"installed": {"token_uri": "https://example.invalid/token"}}), encoding="utf-8"
    )
    client = credentials.client_credentials(environ={"LEXBRIEF_YT_CREDENTIALS": str(path)})
    assert credentials.token_uri(client) == "https://example.invalid/token"
    assert credentials.token_uri({"token_uri": "  https://a/b "}) == "https://a/b"
    assert credentials.token_uri({}) == credentials.GOOGLE_TOKEN_URI
    assert credentials.token_uri(None) == credentials.GOOGLE_TOKEN_URI


# ---------------------------------------------------------------------------- the stored authorisation


def test_token_file_paths_stay_inside_the_admin_directory(settings):
    assert credentials.token_file(settings, "youtube") == (
        Path(settings.admin_root) / "youtube_oauth.json"
    ).resolve()
    with pytest.raises(DistributionError) as raised:
        credentials.token_file(settings, "instagram")
    assert raised.value.kind == "no_token_store"


def test_save_tokens_refuses_an_empty_authorisation(settings):
    for payload in ({}, None):
        with pytest.raises(DistributionError) as raised:
            credentials.save_tokens(settings, "youtube", payload or {})
        assert raised.value.kind == "needs_setup"
    assert not credentials.token_file(settings, "youtube").exists()


def test_save_tokens_leaves_no_partial_file_and_round_trips(settings):
    path = credentials.save_tokens(settings, "youtube", {"refresh_token": REFRESH})
    assert path.is_file()
    assert not path.with_name(path.name + ".part").exists(), "an interrupted write would look valid"
    assert credentials.load_tokens(settings, "youtube")["refresh_token"] == REFRESH
    # Replacing an authorisation is a whole write, not an edit.
    credentials.save_tokens(settings, "youtube", {"access_token": "short-lived"})
    assert "refresh_token" not in credentials.load_tokens(settings, "youtube")


def test_load_tokens_survives_every_way_a_file_can_be_wrong(settings):
    assert credentials.load_tokens(settings, "youtube") == {}
    path = credentials.token_file(settings, "youtube")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")
    assert credentials.load_tokens(settings, "youtube") == {}
    path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
    assert credentials.load_tokens(settings, "youtube") == {}


def test_token_store_findings_name_the_file_not_its_contents(settings):
    requirement = credentials.REQUIREMENTS["youtube"][1]
    assert credentials._token_store(None, requirement).present is False
    assert "no data root" in credentials._token_store(None, requirement).detail
    lonely = credentials.Requirement(
        "x", "token_store", "file", "label", "why", "setup", platform=""
    )
    assert "names no platform token store" in credentials._token_store(settings, lonely).detail

    assert "not written yet" in credentials._token_store(settings, requirement).detail
    path = credentials.token_file(settings, "youtube")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")
    assert "could not be read" in credentials._token_store(settings, requirement).detail
    path.write_text(json.dumps({"access_token": "x"}), encoding="utf-8")
    assert "holds no refresh token" in credentials._token_store(settings, requirement).detail
    path.write_text(json.dumps({"refresh_token": REFRESH, "scopes": ["youtube.upload"]}), "utf-8")
    finding = credentials._token_store(settings, requirement)
    assert finding.present is True
    assert "youtube_oauth.json present" in finding.detail
    assert "scopes: youtube.upload" in finding.detail
    assert REFRESH not in finding.detail


# ------------------------------------------------------------------- options: two honest routes


def test_no_deploy_mode_is_a_choice_not_a_failure(no_binaries):
    readiness = credentials.check("website", environ={"LEXBRIEF_PUBLIC_BASE_URL": SITE_ORIGIN})
    mode = next(f for f in readiness.findings if f.key == "route_selected")
    assert mode.present is False
    assert "nothing pushes it" in mode.detail
    assert not readiness.ready
    # Nothing is satisfied in either option, so the report picks the shorter route to finish.
    assert "LEXBRIEF_DEPLOY_MODE" in readiness.summary


def test_the_existing_deploy_route_does_not_need_cloudflare(with_wrangler):
    """The promise in the docstring: the pre-existing path must not look like a missing credential."""
    env = {"LEXBRIEF_DEPLOY_MODE": "git", "LEXBRIEF_PUBLIC_BASE_URL": SITE_ORIGIN}
    readiness = credentials.check("website", environ=env)
    assert readiness.ready is True
    assert readiness.route == "existing-deploy"
    assert "route: existing-deploy" in readiness.summary
    assert readiness.missing == []


def test_custom_mode_without_a_command_is_caught(with_wrangler):
    env = {"LEXBRIEF_DEPLOY_MODE": "custom", "LEXBRIEF_PUBLIC_BASE_URL": SITE_ORIGIN}
    route = credentials._existing_route(
        credentials.REQUIREMENTS["website"][5], dict(env)
    )
    assert route.present is False
    assert "LEXBRIEF_DEPLOY_COMMAND is empty" in route.detail
    route = credentials._existing_route(
        credentials.REQUIREMENTS["website"][5], {**env, "LEXBRIEF_DEPLOY_COMMAND": "site.ps1"}
    )
    assert route.present is True and "mode custom" in route.detail


def test_cloudflare_needs_all_three_of_its_rows(with_wrangler):
    readiness = credentials.check("website", environ=full_env())
    assert readiness.ready is True and readiness.route == "cloudflare"
    assert readiness.setup_steps == []

    for env in ({**full_env(), "CLOUDFLARE_API_TOKEN": ""},
                {**full_env(), "CLOUDFLARE_ACCOUNT_ID": ""}):
        half = credentials.check("website", environ=env)
        assert half.ready is False, "a tokenless deploy would fail at the vendor's CLI"
        assert "not configured" in half.summary


def test_npx_counts_as_the_vendors_tool(with_wrangler, monkeypatch):
    """Wrangler through npx is the same documented tool, not a route LexBrief invented."""
    found = dict(with_wrangler)
    found.pop("wrangler")
    found["npx"] = "C:\\node\\npx.cmd"
    monkeypatch.setattr(credentials, "_which", lambda name: found.get(name, ""))
    readiness = credentials.check("website", environ=full_env())
    binary = next(f for f in readiness.findings if f.key == "wrangler")
    assert binary.present is True and "npx is on PATH" in binary.detail
    assert readiness.ready is True


def test_a_half_done_cloudflare_setup_names_the_cloudflare_rows(with_wrangler, monkeypatch):
    """The report follows the owner's stated choice instead of suggesting the shorter route."""
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    env = {**full_env(), "CLOUDFLARE_ACCOUNT_ID": ""}
    readiness = credentials.check("website", environ=env)
    assert readiness.preferred_option == "cloudflare"
    missing = [f.name or f.key for f in readiness.missing]
    assert "CLOUDFLARE_ACCOUNT_ID" in missing
    assert "wrangler" in missing
    assert "LEXBRIEF_DEPLOY_MODE" not in missing, "the git/netlify route is not what they chose"


def test_a_repeated_variable_carries_its_key(no_binaries):
    """Two requirements share LEXBRIEF_DEPLOY_MODE; a summary must not print it twice alike."""
    readiness = credentials.check("website", environ={})
    names = [f.name for f in readiness.missing]
    assert names.count("LEXBRIEF_DEPLOY_MODE") == 2
    assert "LEXBRIEF_DEPLOY_MODE:existing_route" in readiness.summary


# ------------------------------------------------------------------------------ manual channels


def test_linkedin_has_nothing_to_set_and_says_so():
    readiness = credentials.check("linkedin", environ={})
    assert readiness.manual_only is True
    assert readiness.ready is True
    assert "manual by design" in readiness.summary
    assert len(readiness.setup_steps) == 1
    assert "linkedin.com" in readiness.setup_steps[0]


def test_require_refuses_an_unconfigured_channel_and_lists_the_steps(settings, no_binaries):
    with pytest.raises(DistributionError) as raised:
        credentials.require("youtube", settings=settings)
    assert raised.value.kind == "needs_setup"
    assert "Steps:" in str(raised.value)
    assert "LEXBRIEF_YT_CREDENTIALS" in str(raised.value)


def test_require_returns_the_readiness_when_the_channel_holds(settings, with_wrangler, monkeypatch):
    for key, value in full_env().items():
        monkeypatch.setenv(key, value)
    readiness = credentials.require("website", settings=settings)
    assert readiness.ready is True and readiness.route == "cloudflare"


# -------------------------------------------------------------------------------------- the feed


def test_the_feed_needs_nothing_locally_and_knows_its_dependency():
    readiness = credentials.check("rss", environ={})
    optional = readiness.findings[0]
    assert optional.requirement.optional is True
    assert optional.as_dict()["blocking"] is False, "an optional row can never block a channel"
    assert readiness.ready is True
    assert readiness.depends_on == "website"
    assert "goes out with the website channel" in readiness.summary


def test_status_block_reports_the_dependency_as_blocking_the_action(settings, no_binaries):
    status = credentials.status_block(settings=settings, environ={})
    rows = {row["platform"]: row for row in status["channels"]}
    assert rows["rss"]["ready"] is True
    assert rows["rss"]["dependency_ready"] is False
    assert rows["rss"]["can_act"] is False, "a feed nobody can reach is not a distribution win"
    assert rows["website"]["can_act"] is False
    assert status["total"] == len(store.PLATFORMS)
    assert status["can_act"] == 0


def test_status_block_separates_manual_from_unconfigured(settings, no_binaries):
    status = credentials.status_block(settings=settings, environ={})
    assert status["manual_channels"] == ["instagram", "linkedin"]
    assert "linkedin" not in status["needs_setup"], "nothing is missing from a manual channel"
    assert status["configured"] == sum(1 for r in status["channels"] if r["ready"])
    assert status["needs_setup"] == [r["platform"] for r in status["channels"] if not r["ready"]]


def test_an_unknown_provider_is_not_assumed_automatic():
    assert credentials._is_manual("instagram-graph") is True
    assert credentials._is_manual("website-deploy") is False
    assert credentials._is_manual("") is True, "unknown stays shut"


def test_audit_joins_the_rows_that_are_still_waiting(conn, settings, monkeypatch):
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    for platform, brief, state in (
        ("instagram", "brf_a", "deferred"),
        ("instagram", "brf_b", "published"),
        ("instagram", "brf_c", "marked_posted"),
        ("instagram", "brf_d", "cancelled"),
        ("linkedin", "brf_a", "package_ready"),
    ):
        store.record(conn, platform=platform, brief_id=brief, state=state)
    rows = {entry["platform"]: entry for entry in credentials.audit(conn, settings=settings)}
    assert rows["instagram"]["rows"] == 4
    assert rows["instagram"]["outstanding"] == 1, "only the deferred pack is still owed"
    assert rows["linkedin"]["outstanding"] == 1
    assert rows["website"]["rows"] == 0
    assert "ready" in rows["website"]


# ---------------------------------------------------------------------------- value access, once


def test_value_reads_only_what_the_environment_holds(no_binaries):
    env = full_env()
    assert credentials.value("website", credentials.CF_TOKEN_ENV, environ=env) == CF_TOKEN
    assert credentials.value("website", "route_selected", environ=env) == ""
    with pytest.raises(DistributionError) as raised:
        credentials.value("website", "no_such_key", environ=env)
    assert raised.value.kind == "unknown_requirement"


def test_a_stored_authorisation_refuses_to_come_back_as_a_value(settings):
    with pytest.raises(DistributionError) as raised:
        credentials.value("youtube", "yt_token", environ={})
    assert raised.value.kind == "needs_setup"
    assert "load_tokens()" in str(raised.value)


# --------------------------------------------------------------------------------- redaction list


def test_secret_values_collects_every_known_credential(settings, tmp_path):
    path = client_file(tmp_path / "client.json")
    credentials.save_tokens(settings, "youtube", {"refresh_token": REFRESH})
    env = full_env(LEXBRIEF_YT_CREDENTIALS=str(path))
    values = credentials.secret_values(settings=settings, environ=env)
    for secret in (CF_TOKEN, CF_ACCOUNT, IG_TOKEN, CLIENT_SECRET, REFRESH):
        assert secret in values, secret
    assert list(values) == sorted(values, key=len, reverse=True), "longest first, so substrings lose"


def test_secret_values_drops_things_too_short_to_mask():
    env = {"CLOUDFLARE_API_TOKEN": "abc", "CLOUDFLARE_ACCOUNT_ID": "abcd"}
    values = credentials.secret_values(environ=env)
    assert "abc" not in values, "a three-character scrub would destroy the report"
    assert "abcd" in values


def test_secret_values_is_not_cached(settings, tmp_path):
    """A token revoked this minute must stop being treated as live."""
    env = dict(full_env())
    assert CF_TOKEN in credentials.secret_values(environ=env)
    env.pop("CLOUDFLARE_API_TOKEN")
    assert CF_TOKEN not in credentials.secret_values(environ=env)


def test_secret_json_keys_cover_the_token_exchange_shapes():
    for key in ("access_token", "refresh_token", "client_secret"):
        assert key in credentials.SECRET_JSON_KEYS


# -------------------------------------------------------------------------- the owner-facing text


def test_describe_prints_state_then_steps(no_binaries):
    lines = credentials.describe(credentials.check("website", environ={}))
    assert lines[0].startswith("website: not configured")
    assert any(line.startswith("  [missing]") for line in lines)
    assert any(line.startswith("  → ") for line in lines)
    assert all(line.startswith(("website", "  ")) for line in lines)
    assert "—" in " ".join(lines), "a requirement with no variable name still gets a column"


def test_describe_of_a_readiness_mapping_reads_the_same(settings, with_wrangler):
    readiness = credentials.check("website", environ=full_env())
    as_lines = credentials.describe(readiness)
    from_dict = credentials.describe(readiness.as_dict())
    assert as_lines == from_dict, "the panel and the terminal must not paraphrase each other"


def test_markdown_table_states_the_honest_counts_and_the_rule(conn, settings, no_binaries):
    status = credentials.status_block(settings=settings, environ={}, conn=conn)
    lines = credentials.render_markdown(status)
    header = "\n".join(lines[:8])
    assert "Channels ready to act without a person: **0 of 5**" in header
    assert "no value is ever stored or printed" in header
    body = "\n".join(lines)
    assert "| linkedin | manual step |" in body
    assert "| website | needs setup |" in body
    assert "✓" in body and "✗" in body


def test_markdown_of_a_configured_channel_shows_only_the_table(with_wrangler):
    env = full_env()
    status = credentials.status_block(environ=env)
    lines = credentials.render_markdown(status)
    assert any("| website | ready | `website-deploy`" in line for line in lines)
    assert "Cloudflare API token" not in "\n".join(
        line for line in lines if line.startswith("**website**")
    ), "a channel with nothing outstanding gets no step list"


# ---------------------------------------------------------------------------- deploy command form


def test_the_owner_override_beats_everything(with_wrangler):
    env = {"LEXBRIEF_PAGES_COMMAND": "publish.cmd {exports}", **full_env()}
    assert credentials.deploy_command(env) == "publish.cmd {exports}"


def test_the_command_is_the_documented_form_or_nothing(with_wrangler):
    assert credentials.deploy_command({}) == credentials.DEFAULT_PAGES_COMMAND


def test_npx_uses_wranglers_exact_documented_invocation(monkeypatch):
    monkeypatch.setattr(credentials, "_which", lambda name: "C:\\node\\npx.cmd" if name == "npx" else "")
    assert credentials.deploy_command({}) == "npx wrangler pages deploy {exports}"


def test_no_tool_means_no_command(monkeypatch):
    """Better an empty string the adapter reports than a command that would fail."""
    monkeypatch.setattr(credentials, "_which", lambda name: "")
    assert credentials.deploy_command({}) == ""


def test_public_base_is_never_composed_from_a_pattern():
    assert credentials.public_base({}) == ""
    assert credentials.public_base({"LEXBRIEF_PUBLIC_BASE_URL": f"{SITE_ORIGIN}/"}) == SITE_ORIGIN
    assert credentials.public_base({"LEXBRIEF_PUBLIC_BASE_URL": "   "}) == ""
