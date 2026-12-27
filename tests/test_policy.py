"""The zero-cost policy: what it permits, and the ways it refuses."""

from __future__ import annotations

import pytest

from lexbrief import policy
from lexbrief.scraper.registry import SOURCES


# -- flags ----------------------------------------------------------------


def test_flags_keep_every_paid_switch_off_and_report_the_envelope() -> None:
    # LXB-ENG-SPEC-001 §16.5: the envelope is ₹1,000 a month; every Boolean switch
    # stays False and nothing in the environment can flip one.
    assert policy.BUDGET_INR == 1000.0
    assert policy.FLAGS["AI_BUDGET_INR"] == policy.BUDGET_INR
    assert all(value is False for key, value in policy.FLAGS.items() if key != "AI_BUDGET_INR")
    with pytest.raises(TypeError):
        policy.FLAGS["ALLOW_PAID_AI"] = True  # type: ignore[index]


def test_no_environment_variable_can_enable_paid_work(monkeypatch) -> None:
    for name in ("ALLOW_PAID_AI", "LEXBRIEF_ALLOW_PAID_IMAGE_GENERATION", "AI_BUDGET_INR"):
        monkeypatch.setenv(name, "true")
    from lexbrief.config import Settings

    settings = Settings.from_env()
    assert policy.FLAGS["ALLOW_PAID_AI"] is False
    assert "allow_paid" not in settings.as_dict()


# -- deny by default ------------------------------------------------------


def test_unknown_host_is_refused() -> None:
    with pytest.raises(policy.PolicyViolation, match="loopback"):
        policy.guard("https://someone-elses-gpu.example/v1/generate", capability="model")
    with pytest.raises(policy.PolicyViolation, match="not on the allow-list"):
        policy.guard("https://someone-elses-api.example/v1/generate", capability="image")


def test_non_http_scheme_is_refused() -> None:
    with pytest.raises(policy.PolicyViolation, match="only http"):
        policy.guard("file:///C:/LexBrief/data/lexbrief.db", capability="news")
    with pytest.raises(policy.PolicyViolation):
        policy.guard("ftp://files.example/x", capability="news")


def test_model_capability_is_loopback_only() -> None:
    assert policy.guard("http://127.0.0.1:11434/api/generate", capability="model")
    assert policy.guard("http://localhost:11434/api/tags", capability="model")
    with pytest.raises(policy.PolicyViolation, match="loopback"):
        policy.guard("http://203.0.113.9:11434/api/generate", capability="model")


def test_subdomains_of_an_allowed_host_are_allowed() -> None:
    assert policy.guard("https://cdn.openai.com/blog.xml", capability="news")
    with pytest.raises(policy.PolicyViolation):
        policy.guard("https://notopenai.com.evil.test/blog", capability="news")


# -- metered hosts --------------------------------------------------------


@pytest.mark.parametrize(
    "url, capability",
    [
        ("https://api.openai.com/v1/chat/completions", "image"),
        ("https://fal.run/fal-ai/flux/schnell", "image"),
        ("https://api.runwayml.com/v1/generate", "video"),
        ("https://api.elevenlabs.io/v1/text-to-speech", "tts"),
        ("https://api.deepinfra.com/v1/openai/chat", "model"),
        ("https://router.huggingface.co/flux", "image"),
        ("https://api-inference.huggingface.co/models/x", "image"),
        ("https://api.stripe.com/v1/checkout", "publish"),
    ],
)
def test_metered_hosts_are_blocked_even_when_a_capability_would_allow_them(
    url: str, capability: str
) -> None:
    with pytest.raises(policy.PolicyViolation, match="metered or billing-gated"):
        policy.guard(url, capability=capability)


def test_billing_shaped_path_is_refused_on_an_allowed_host() -> None:
    with pytest.raises(policy.PolicyViolation, match="billing"):
        policy.guard("https://huggingface.co/billing/checkout", capability="image")


def test_free_space_api_is_permitted() -> None:
    assert policy.guard(
        "https://black-forest-labs-flux-1-schnell.hf.space/gradio_api/call/text_to_image",
        capability="image",
    )


# -- paid fallback --------------------------------------------------------


def test_a_paid_fallback_cannot_be_recorded_as_a_cost() -> None:
    for amount in (0.01, 1, "2", 0.5):
        with pytest.raises(policy.PolicyViolation, match="budget"):
            policy.assert_free(amount, provider="flux-space")
    policy.assert_free(0)
    policy.assert_free(0.0, provider="local-graphics")


def test_inventing_a_cost_string_is_a_violation_not_a_crash() -> None:
    with pytest.raises(policy.PolicyViolation, match="not a number"):
        policy.assert_free("free-as-in-beer", provider="x")


def test_deferred_is_the_documented_outcome_when_free_work_is_unavailable() -> None:
    assert policy.report()["outcome_when_unavailable"] == "DEFERRED"


# -- manual-only providers -------------------------------------------------


def test_perchance_may_not_be_called_by_code() -> None:
    assert policy.automatic_generation_allowed("perchance") is False
    assert policy.automatic_generation_allowed("local-graphics") is True
    with pytest.raises(policy.PolicyViolation, match="manual-only"):
        policy.guard(
            "https://perchance.org/ai-text-to-image-generator",
            capability="manual",
            provider="perchance",
        )


def test_manual_capability_reaches_the_perchance_page_for_the_owner() -> None:
    assert policy.guard(
        "https://perchance.org/ai-text-to-image-generator", capability="manual"
    )
    with pytest.raises(policy.PolicyViolation):
        policy.guard("https://perchance.org/ai-text-to-image-generator", capability="image")


# -- integration with the existing pipeline --------------------------------


def test_every_registered_source_is_permitted_for_news_ingestion() -> None:
    """Adding a source without allowing its host must fail here, not at 4am."""
    for name, spec in SOURCES.items():
        base = getattr(spec, "base_url", "") or ""
        if not base:
            continue
        policy.guard(base, capability="news", provider=name)
        for feed in getattr(spec, "feeds", ()) or ():
            policy.guard(str(feed), capability="news", provider=name)
        for listing in getattr(spec, "listings", ()) or ():
            url = listing if isinstance(listing, str) else getattr(listing, "url", "")
            if url.startswith("http"):
                policy.guard(url, capability="news", provider=name)


def test_report_matches_the_engine_the_panel_shows() -> None:
    payload = policy.report()
    assert payload["budget_inr"] == policy.BUDGET_INR == 1000.0
    assert payload["envelope"] == {
        "budget_inr": 1000.0,
        "warn_inr": 640.0,
        "automation_stop_inr": 800.0,
        "owner_reserve_inr": 200.0,
    }
    assert payload["flags_editable"] is False
    names = {entry["capability"] for entry in payload["capabilities"]}
    assert {"news", "model", "image", "video", "publish"} <= names
    assert any("hf.space" in entry["hosts"] for entry in payload["capabilities"])
    assert "api.openai.com" in payload["blocked_hosts"]
