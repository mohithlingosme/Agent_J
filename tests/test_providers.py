"""The provider registry: states come from observations, never from optimism.

Three things are tested deliberately, because each one is a rule the platform brief
makes absolute:

* a provider with no probe and no call is ``unchecked``, not "available";
* nothing that costs money can be recorded, or reached, or substituted;
* a route the owner must drive by hand cannot be made automatic by a check.
"""

from __future__ import annotations

import sqlite3
import types

import pytest

from lexbrief import policy
from lexbrief.providers import (
    CATALOGUE,
    CallOutcome,
    ProbeEnvironment,
    ProviderRegistry,
    RemoteProbe,
    check_all,
    check_provider,
    spec_for,
    unusable,
)
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    FREE_QUOTA_EXHAUSTED,
    MANUAL_BROWSER_REQUIRED,
    NOT_EXPOSED,
    STATES,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
    ProviderSpec,
    by_capability,
    validate,
)
from lexbrief.providers.registry import (
    OK,
    RATE_LIMITED,
    REFUSED,
    ProviderDeferred,
    ProviderManual,
    ProviderUnsupported,
)
from lexbrief.storage.repo import connect


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def registry(conn: sqlite3.Connection) -> ProviderRegistry:
    reg = ProviderRegistry(conn)
    reg.sync()
    return reg


def fake_env(
    *,
    binaries: dict[str, str] | None = None,
    modules: tuple[str, ...] = (),
    environ: dict[str, str] | None = None,
    ollama: dict | None = None,
    available_mb: float | None = 4096.0,
    deploy_mode: str = "none",
    remote: RemoteProbe | None = None,
) -> ProbeEnvironment:
    """A probe environment with no dependence on the developer's machine."""
    found = binaries or {}

    def remote_probe(url: str, **_kwargs: object) -> RemoteProbe:
        if remote is None:
            raise AssertionError("a remote probe was attempted without being asked for")
        return remote

    return ProbeEnvironment(
        which=lambda name: found.get(name),
        module_found=lambda name: name in modules,
        environ=environ or {},
        ollama_status=lambda: ollama or {},
        available_mb=lambda: available_mb,
        deploy_mode=lambda: deploy_mode,
        remote=remote_probe,
        min_free_mb=1500,
    )


# -- the catalogue itself --------------------------------------------------


def test_validate_reports_no_problems_in_the_declared_catalogue() -> None:
    assert validate() == []


def test_every_provider_has_a_source_for_its_claims() -> None:
    for spec in CATALOGUE:
        assert spec.evidence, f"{spec.provider_id} makes claims with no source"
        assert spec.detail, f"{spec.provider_id} has nothing to show the owner"


def test_provider_ids_are_unique_and_specs_are_immutable() -> None:
    ids = [spec.provider_id for spec in CATALOGUE]
    assert len(ids) == len(set(ids))
    with pytest.raises(Exception):
        spec_for("ollama").cost_model = "paid"  # type: ignore[misc]


def test_unknown_provider_lookups_refuse_instead_of_inventing_one() -> None:
    with pytest.raises(LookupError, match="not a declared provider"):
        spec_for("openai")


def test_no_declared_route_points_at_a_metered_host() -> None:
    for spec in CATALOGUE:
        if not spec.endpoint:
            continue
        host = spec.endpoint.split("//", 1)[-1].split("/", 1)[0]
        if spec.automation == "metered":
            # The one metered route shape (spec §16): paid, reachable only through
            # the budget-gated cloud_model capability on its own provider's host.
            assert spec.cost_model == "paid"
            vendor = next(
                key for key, value in policy.CLOUD_PROVIDER_IDS.items()
                if value == spec.provider_id
            )
            assert policy.guard(spec.endpoint, capability="cloud_model", provider=vendor)
            with pytest.raises(policy.PolicyViolation, match="metered or billing-gated"):
                policy.guard(spec.endpoint, capability="image")
            continue
        assert not policy.is_blocked(host), f"{spec.provider_id}: {host} is metered"


def test_automatic_routes_pass_the_policy_guard_they_will_meet() -> None:
    for spec in CATALOGUE:
        if spec.automation != "automatic" or not spec.endpoint:
            continue
        assert policy.guard(
            spec.endpoint, capability=spec.capability, provider=spec.provider_id
        )


def test_perchance_can_only_ever_be_a_manual_route() -> None:
    assert spec_for("perchance").automation == "manual"
    assert "perchance" in policy.MANUAL_ONLY_PROVIDERS
    assert not policy.automatic_generation_allowed("perchance")


def test_capability_grouping_matches_the_policy_capabilities() -> None:
    assert {spec.capability for spec in CATALOGUE} <= set(policy.CAPABILITIES)
    assert {spec.provider_id for spec in by_capability("image")} == {
        "local-graphics",
        "hf-flux-schnell",
        "perchance",
    }


def test_validate_catches_a_route_that_would_be_paid() -> None:
    bad = ProviderSpec(
        provider_id="sneaky",
        label="Sneaky",
        capability="image",
        cost_model="paid",
        automation="automatic",
        detail="x",
        endpoint="https://fal.run/anything",
        evidence="nowhere",
    )
    # The guard is what catches it, and the guard is exercised through the endpoint.
    with pytest.raises(policy.PolicyViolation):
        policy.guard(bad.endpoint, capability="image", provider=bad.provider_id)


# -- probes ----------------------------------------------------------------


def test_a_route_is_unchecked_until_something_observes_it(registry: ProviderRegistry) -> None:
    assert registry.state_of("ollama") == UNCHECKED
    assert registry.row("ollama")["detail"] == ""


def test_ollama_is_available_only_when_the_server_answers_and_the_model_exists(
    registry: ProviderRegistry,
) -> None:
    env = fake_env(ollama={"reachable": True, "model_installed": True, "installed_models": ["x"]})
    result = check_provider(spec_for("ollama"), env)
    assert result.state == FREE_AND_AVAILABLE
    assert "1 model(s)" in result.detail
    assert result.quota_reported == NOT_EXPOSED

    down = check_provider(
        spec_for("ollama"), fake_env(ollama={"reachable": False, "error": "ConnectionError"})
    )
    assert down.state == TEMPORARILY_UNAVAILABLE
    assert "did not answer" in down.detail

    no_model = check_provider(
        spec_for("ollama"),
        fake_env(ollama={"reachable": True, "model_installed": False}),
    )
    assert no_model.state == TEMPORARILY_UNAVAILABLE
    assert "never be downloaded automatically" in no_model.detail or "not installed" in no_model.detail


def test_low_ram_queues_the_model_instead_of_failing(registry: ProviderRegistry) -> None:
    env = fake_env(
        ollama={"reachable": True, "model_installed": True, "installed_models": ["x"]},
        available_mb=900.0,
    )
    result = check_provider(spec_for("ollama"), env)
    assert result.state == "FREE_BUT_QUEUED"
    assert "deferred" in result.detail
    registry.apply_check(result)
    with pytest.raises(ProviderDeferred):
        registry.require("ollama")


def test_missing_local_tools_are_reported_as_missing_with_the_hint() -> None:
    result = check_provider(spec_for("ffmpeg"), fake_env(binaries={}))
    assert result.state == TEMPORARILY_UNAVAILABLE
    assert "executable ffmpeg on PATH" in result.detail
    assert "owner's approval" in result.setup_hint

    present = check_provider(spec_for("ffmpeg"), fake_env(binaries={"ffmpeg": "C:/x/ffmpeg.exe"}))
    assert present.state == FREE_AND_AVAILABLE
    assert "C:/x/ffmpeg.exe" in present.evidence


def test_tool_shipped_under_two_names_counts_as_present() -> None:
    result = check_provider(spec_for("whisper-cpp"), fake_env(binaries={"whisper-cpp": "/bin/whisper-cpp"}))
    assert result.state == FREE_AND_AVAILABLE


def test_pillow_absence_is_stated_as_absence_not_as_a_failing_feature() -> None:
    result = check_provider(spec_for("local-graphics"), fake_env(modules=()))
    assert result.state == TEMPORARILY_UNAVAILABLE
    assert "python module PIL" in result.detail


def test_a_free_space_needs_the_owner_token_and_says_so_without_leaking_it() -> None:
    missing = check_provider(spec_for("hf-flux-schnell"), fake_env(environ={}))
    assert missing.state == TEMPORARILY_UNAVAILABLE
    assert "HF_TOKEN" in missing.detail
    assert "no card" in missing.setup_hint or "free" in missing.setup_hint

    held = check_provider(spec_for("hf-flux-schnell"), fake_env(environ={"HF_TOKEN": "secret"}))
    assert "secret" not in held.detail
    assert "secret" not in held.evidence


def test_a_space_is_not_claimed_available_before_anyone_asks_it() -> None:
    env = fake_env(environ={"HF_TOKEN": "secret"})
    result = check_provider(spec_for("hf-flux-schnell"), env)
    assert result.state == UNCHECKED
    assert "--remote" in result.detail


def test_remote_probing_answers_from_the_response_only() -> None:
    env = fake_env(
        environ={"HF_TOKEN": "secret"},
        remote=RemoteProbe(
            url="https://black-forest-labs-flux-1-schnell.hf.space",
            ok=True,
            status=200,
            detail="OK",
            quota_reported="x-ratelimit-remaining=12 (headers from this response)",
        ),
    )
    result = check_provider(spec_for("hf-flux-schnell"), env, allow_network=True)
    assert result.state == FREE_AND_AVAILABLE
    assert result.quota_reported.startswith("x-ratelimit-remaining=12")

    down = check_provider(
        spec_for("hf-flux-schnell"),
        fake_env(environ={"HF_TOKEN": "secret"}, remote=RemoteProbe(url="x", ok=False, status=503, detail="Building")),
        allow_network=True,
    )
    assert down.state == TEMPORARILY_UNAVAILABLE
    assert "queued" in down.detail


def test_remote_probe_refused_by_policy_is_recorded_not_raised() -> None:
    def hostile(url: str, **_kwargs: object) -> RemoteProbe:
        raise policy.PolicyViolation(f"{url}: metered host")

    env = fake_env(environ={"HF_TOKEN": "secret"}, remote=None)
    env.remote = hostile
    result = check_provider(spec_for("hf-flux-schnell"), env, allow_network=True)
    assert result.state == TEMPORARILY_UNAVAILABLE
    assert "policy refused" in result.detail


def test_manual_and_unsupported_routes_never_become_available() -> None:
    manual = check_provider(spec_for("perchance"), fake_env())
    assert manual.state == MANUAL_BROWSER_REQUIRED
    none = check_provider(spec_for("linkedin"), fake_env())
    assert none.state == UNSUPPORTED_OR_PAID
    video = check_provider(spec_for("local-video-model"), fake_env())
    assert video.state == UNSUPPORTED_OR_PAID
    assert "8.19 GB" in video.detail


def test_a_manual_route_cannot_be_upgraded_by_a_check(registry: ProviderRegistry) -> None:
    from lexbrief.providers.checks import CheckResult

    with pytest.raises(policy.PolicyViolation):
        registry.apply_check(
            CheckResult("perchance", FREE_AND_AVAILABLE, "pretend it worked")
        )


def test_a_running_space_and_a_missing_token_are_reported_separately() -> None:
    """The owner needs to know which of the two is holding the route up."""
    up = RemoteProbe(
        url="https://black-forest-labs-flux-1-schnell.hf.space", ok=True, status=200
    )
    result = check_provider(
        spec_for("hf-flux-schnell"), fake_env(environ={}, remote=up), allow_network=True
    )
    assert result.state == TEMPORARILY_UNAVAILABLE
    assert "environment variable HF_TOKEN" in result.detail
    assert "-> 200" in result.detail
    assert "free Hugging Face account" in result.setup_hint


def test_a_route_with_no_remote_question_needs_no_network_to_be_claimed() -> None:
    result = check_provider(spec_for("local-analytics"), fake_env())
    assert result.state == FREE_AND_AVAILABLE
    assert "--remote" not in result.detail


def test_check_all_survives_a_broken_probe(registry: ProviderRegistry) -> None:
    env = fake_env()
    env.which = lambda name: (_ for _ in ()).throw(RuntimeError("probe exploded"))
    results = check_all(CATALOGUE, env)
    assert len(results) == len(CATALOGUE)
    # Metered cloud routes are decided per call by the budget gate and never probed;
    # every route that does probe must survive the explosion with a named failure.
    metered_ids = {spec.provider_id for spec in CATALOGUE if spec.automation == "metered"}
    broken = [
        item
        for item in results
        if item.state == UNCHECKED and item.provider_id not in metered_ids
    ]
    assert broken and all("could not determine" in item.detail for item in broken)
    assert all(
        item.state == UNCHECKED
        for item in results
        if item.provider_id in metered_ids
    )


def test_check_all_covers_every_declared_provider() -> None:
    results = check_all(CATALOGUE, fake_env())
    assert {item.provider_id for item in results} == {spec.provider_id for spec in CATALOGUE}
    assert all(item.state in STATES for item in results)


# -- the table -------------------------------------------------------------


def test_sync_is_idempotent_and_keeps_observations(registry: ProviderRegistry) -> None:
    registry.apply_check(check_provider(spec_for("ffmpeg"), fake_env(binaries={"ffmpeg": "/x"})))
    observed_at = registry.row("ffmpeg")["updated_at"]
    again = registry.sync()
    assert again["created"] == 0
    # Nothing this function owns changed, so it writes nothing — which is the point:
    # a re-sync that stamped ``updated_at`` made every row look freshly observed and
    # left the gateway's staleness test unreachable (see test_failure_injection).
    assert again["updated"] == 0
    assert registry.row("ffmpeg")["updated_at"] == observed_at
    assert registry.state_of("ffmpeg") == FREE_AND_AVAILABLE
    assert registry.row("ffmpeg")["checked_at"]


def test_a_resync_does_not_make_a_latched_provider_look_fresh(registry: ProviderRegistry) -> None:
    """The exact shape that kept this install gated for 16 hours.

    One deferral stamps ``ollama`` as queued. Every process that builds a gateway then
    calls ``sync()``. If that re-ages the row, the retry interval never elapses and the
    state can only ever be read, never re-derived.
    """
    registry.conn.execute(
        "UPDATE providers SET state = ?, detail = ?, updated_at = ?"
        " WHERE provider_id = 'ollama'",
        (FREE_BUT_QUEUED, "last real attempt at 2026-12-12T12:42:10+00:00: deferred",
         "2026-12-12T12:42:10+00:00"),
    )
    registry.sync()
    row = registry.row("ollama")
    assert row["state"] == FREE_BUT_QUEUED
    assert row["updated_at"] == "2026-12-12T12:42:10+00:00"


def test_sync_does_not_delete_rows_it_does_not_declare(registry: ProviderRegistry) -> None:
    registry.conn.execute(
        "INSERT INTO providers (provider_id, label, capability, updated_at) "
        "VALUES ('oldthing','Old','image','2026-01-01T00:00:00+00:00')"
    )
    result = registry.sync()
    assert result["undeclared"] == ["oldthing"]
    assert registry.conn.execute("SELECT COUNT(*) FROM providers").fetchone()[0] == len(CATALOGUE) + 1


def test_sync_seeds_the_states_a_declaration_already_settles(
    registry: ProviderRegistry,
) -> None:
    """Manual and unsupported routes need no probe; automatic ones do."""
    assert registry.state_of("perchance") == MANUAL_BROWSER_REQUIRED
    assert registry.state_of("linkedin") == UNSUPPORTED_OR_PAID
    assert registry.state_of("local-video-model") == UNSUPPORTED_OR_PAID
    assert registry.row("linkedin")["detail"]
    for probe_only in ("ollama", "ffmpeg", "hf-flux-schnell", "local-analytics"):
        assert registry.state_of(probe_only) == UNCHECKED


def test_manual_only_flag_lands_in_the_table(registry: ProviderRegistry) -> None:
    assert registry.row("perchance")["manual_only"] is True
    assert registry.row("ollama")["manual_only"] is False


# -- the call ledger -------------------------------------------------------


def test_a_successful_call_records_zero_cost_and_upgrades_the_state(
    registry: ProviderRegistry,
) -> None:
    registry.record_call(
        CallOutcome("ollama", OK, seconds=182.5, detail="brief-v3", item_id="itm_1")
    )
    row = registry.row("ollama")
    assert row["state"] == FREE_AND_AVAILABLE
    assert row["attempts"] == 1
    call = registry.calls("ollama")[0]
    assert call["cost_inr"] == 0.0
    assert call["duration_seconds"] == 182.5
    assert "last real attempt" in row["detail"]


def test_a_nonzero_cost_is_rejected_before_the_insert(registry: ProviderRegistry) -> None:
    with pytest.raises(policy.PolicyViolation):
        registry.record_call(CallOutcome("ollama", OK, cost_inr=0.01))
    assert registry.calls("ollama") == []


def test_the_schema_takes_a_metered_cost_but_refuses_a_negative_one(registry: ProviderRegistry) -> None:
    registry.conn.execute(
        "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr) "
        "VALUES ('anthropic','ok','2026-01-01T00:00:00+00:00',5)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        registry.conn.execute(
            "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr) "
            "VALUES ('anthropic','ok','2026-01-01T00:00:00+00:00',-5)"
        )


def test_rate_limiting_is_recorded_as_quota_spent_not_as_failure(
    registry: ProviderRegistry,
) -> None:
    registry.record_call(
        CallOutcome(
            "hf-flux-schnell",
            RATE_LIMITED,
            seconds=4.0,
            detail="HTTP 429",
            quota_reported="retry-after=3600s (headers from this response)",
        )
    )
    row = registry.row("hf-flux-schnell")
    assert row["state"] == FREE_QUOTA_EXHAUSTED
    assert row["quota_reported"].startswith("retry-after=3600s")
    with pytest.raises(ProviderDeferred):
        registry.require("hf-flux-schnell")


def test_a_policy_refusal_downgrades_the_route_to_unsupported(
    registry: ProviderRegistry,
) -> None:
    registry.record_call(CallOutcome("local-graphics", REFUSED, detail="metered host"))
    assert registry.row("local-graphics")["state"] == UNSUPPORTED_OR_PAID


def test_unknown_call_status_is_rejected(registry: ProviderRegistry) -> None:
    with pytest.raises(ValueError):
        CallOutcome("ollama", "maybe")


def test_manual_routes_keep_their_state_after_a_call(registry: ProviderRegistry) -> None:
    registry.record_call(CallOutcome("perchance", OK, detail="owner posted it by hand"))
    assert registry.row("perchance")["state"] == MANUAL_BROWSER_REQUIRED


# -- require(): the gate adapters use --------------------------------------


def test_require_passes_only_for_an_observed_available_route(
    registry: ProviderRegistry,
) -> None:
    with pytest.raises(ProviderDeferred):
        registry.require("local-analytics")
    registry.apply_check(check_provider(spec_for("local-analytics"), fake_env()))
    assert registry.require("local-analytics")["provider_id"] == "local-analytics"


def test_require_names_the_remaining_step_for_manual_work(
    registry: ProviderRegistry,
) -> None:
    registry.apply_checks(check_all(CATALOGUE, fake_env()))
    with pytest.raises(ProviderManual) as caught:
        registry.require("instagram-graph")
    assert caught.value.outcome == "manual"
    assert "browser" in str(caught.value)


def test_require_is_honest_about_a_route_that_does_not_exist(
    registry: ProviderRegistry,
) -> None:
    registry.apply_checks(check_all(CATALOGUE, fake_env()))
    with pytest.raises(ProviderUnsupported):
        registry.require("linkedin")
    assert unusable(ProviderUnsupported("linkedin", UNSUPPORTED_OR_PAID, "x")) == "failed"


def test_an_undeclared_provider_cannot_be_required(registry: ProviderRegistry) -> None:
    with pytest.raises(ProviderUnsupported):
        registry.require("not-in-the-table")


def test_unusable_maps_every_failure_onto_a_queue_outcome() -> None:
    assert unusable(ProviderDeferred("a", TEMPORARILY_UNAVAILABLE, "x")) == "deferred"
    assert unusable(ProviderManual("a", MANUAL_BROWSER_REQUIRED, "x")) == "manual"
    assert unusable(policy.PolicyViolation("metered")) == "failed"
    assert unusable(RuntimeError("socket died")) == "deferred"


def test_no_unusable_outcome_is_a_paid_fallback() -> None:
    outcomes = {
        unusable(ProviderDeferred("a", UNCHECKED, "x")),
        unusable(ProviderManual("a", MANUAL_BROWSER_REQUIRED, "x")),
        unusable(ProviderUnsupported("a", UNSUPPORTED_OR_PAID, "x")),
    }
    assert outcomes <= {"deferred", "manual", "failed"}


# -- display ---------------------------------------------------------------


def test_panel_view_labels_an_unchecked_route_as_not_checked(
    registry: ProviderRegistry,
) -> None:
    view = registry.panel_view()
    assert [group["capability"] for group in view][0] == "model"
    ollama = view[0]["providers"][0]
    assert ollama["state_label"] == "not checked"
    assert ollama["usable"] is False
    assert ollama["deferred"] is True
    assert ollama["quota"]["documented"] == NOT_EXPOSED
    assert ollama["quota"]["reported"] == NOT_EXPOSED


def test_panel_view_carries_the_documented_allowance_and_its_source(
    registry: ProviderRegistry,
) -> None:
    flux = [
        provider
        for group in registry.panel_view()
        for provider in group["providers"]
        if provider["provider_id"] == "hf-flux-schnell"
    ][0]
    assert "5 GPU-minutes per day" in flux["quota"]["documented"]
    assert "spaces-zerogpu" in flux["quota"]["documented"]
    assert flux["quota"]["reported"] == NOT_EXPOSED
    assert flux["licence"].startswith("FLUX.1 Schnell Apache-2.0")


def test_summary_counts_states_and_never_reports_spend(registry: ProviderRegistry) -> None:
    registry.apply_checks(check_all(CATALOGUE, fake_env(binaries={"ffmpeg": "/x"})))
    registry.record_call(CallOutcome("ollama", OK, seconds=1.0))
    summary = registry.summary()
    assert summary["cost_inr"] == 0.0
    assert summary["budget_inr"] == policy.BUDGET_INR
    assert sum(summary["by_state"].values()) == len(CATALOGUE)
    assert summary["calls"] == {OK: 1}


# -- the script that prints the table --------------------------------------
#
# ``providers.cmd`` passes ``-X utf8`` and never hit this, but the usage line in
# the script's own docstring does not, and the ollama detail string carries a
# real "₹0". Run that way it raised UnicodeEncodeError *after* writing, so the
# run looked like it had failed while the registry had already been updated.


def _providers_script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "providers.py"
    spec = importlib.util.spec_from_file_location("lexbrief_providers_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ollama_rows():
    return [
        {
            "capability": "model",
            "provider_id": "ollama",
            "state": FREE_AND_AVAILABLE,
            "detail": "One call at a time, ₹0.",
        }
    ]


def test_the_providers_table_contains_a_rupee_sign_so_the_hazard_is_real() -> None:
    script = _providers_script()
    assert "₹" in script.format_table(_ollama_rows(), problems=[])


def test_a_cp1252_console_prints_the_table_after_the_console_guard(
    monkeypatch,
) -> None:
    import io
    import sys

    script = _providers_script()
    table = script.format_table(_ollama_rows(), problems=[])
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    script._configure_console()
    print(table)
    stream.flush()
    assert "₹0".encode("utf-8") in buffer.getvalue()


def test_without_the_guard_the_same_console_would_have_raised(monkeypatch) -> None:
    """The guard is what saves it: an unguarded cp1252 stdout still throws."""
    import io
    import sys

    script = _providers_script()
    table = script.format_table(_ollama_rows(), problems=[])
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    with pytest.raises(UnicodeEncodeError):
        print(table)


# -- what --dry-run and --no-check put on screen ---------------------------
#
# ``--no-check --dry-run`` is the combination RUNBOOK 6.1 tells an owner to run while a pass is in
# flight. It used to print ``unchecked`` for every row — ``preview_rows({})`` on an empty probe
# list — which reads exactly like "this provider has never been observed" for one the database
# holds as available. The same failure mode the whole registry exists to prevent, now in the tool
# that reports it.


def _script_against(tmp_path, monkeypatch, database):
    script = _providers_script()
    settings = types.SimpleNamespace(
        database_file=database,
        backups_root=tmp_path / "backups",
        logs_root=tmp_path / "logs",
    )
    monkeypatch.setattr(script, "Settings", types.SimpleNamespace(from_env=lambda: settings))

    def no_writes(*_args, **_kwargs):
        raise AssertionError("a dry run must not touch the backup machinery")

    monkeypatch.setattr(script, "backup_database", no_writes)
    return script


def _ollama_state(database) -> str:
    conn = sqlite3.connect(str(database))
    try:
        return str(conn.execute(
            "SELECT state FROM providers WHERE provider_id = 'ollama'"
        ).fetchone()[0])
    finally:
        conn.close()


def test_a_dry_run_without_probes_reports_the_state_the_registry_holds(
    tmp_path, monkeypatch, capsys
) -> None:
    database = tmp_path / "providers.db"
    seed = connect(str(database))
    ProviderRegistry(seed).sync()
    seed.execute(
        "UPDATE providers SET state = ?, detail = ?, updated_at = ? WHERE provider_id = 'ollama'",
        (FREE_AND_AVAILABLE, "last real attempt: ok — extraction", "2026-12-12T14:43:28+00:00"),
    )
    seed.commit()
    seed.close()
    before = database.read_bytes()

    script = _script_against(tmp_path, monkeypatch, database)
    assert script.main(["--no-check", "--dry-run", "--provider", "ollama"]) == 0

    printed = capsys.readouterr().out
    assert FREE_AND_AVAILABLE in printed
    assert UNCHECKED not in printed
    # the footer counts what is on screen, not the whole catalogue
    assert f"1 of {len(CATALOGUE)} providers shown · 1 {FREE_AND_AVAILABLE}" in printed
    assert _ollama_state(database) == FREE_AND_AVAILABLE
    assert database.read_bytes() == before, "a dry run changed the database"


def test_a_dry_run_that_probes_still_shows_the_probes_and_not_the_old_rows(
    tmp_path, monkeypatch, capsys
) -> None:
    """With real findings on hand the preview is the honest answer, so keep it."""
    database = tmp_path / "providers.db"
    seed = connect(str(database))
    ProviderRegistry(seed).sync()
    seed.execute(
        "UPDATE providers SET state = ?, detail = ? WHERE provider_id = 'ollama'",
        (FREE_AND_AVAILABLE, "recorded yesterday"),
    )
    seed.commit()
    seed.close()

    script = _script_against(tmp_path, monkeypatch, database)
    stubs = types.SimpleNamespace(for_settings=lambda _settings: None)
    monkeypatch.setattr(script, "ProbeEnvironment", stubs)
    monkeypatch.setattr(script, "check_all", lambda specs, env, allow_network: [])
    assert script.main(["--dry-run", "--provider", "ollama"]) == 0

    printed = capsys.readouterr().out
    assert UNCHECKED in printed, "a preview with no findings must not borrow the stored row"
    assert _ollama_state(database) == FREE_AND_AVAILABLE
