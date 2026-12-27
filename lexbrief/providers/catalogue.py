"""The declared provider list — one row per route, with the source of each claim.

Why a declared list at all: the platform brief forbids silent paid fallback and
invented capability claims, and both become easy the moment an adapter decides for
itself which service to use. So every route this platform can take is written down
here once, with four things the panel shows verbatim:

* ``automation`` — ``automatic`` (code may call it), ``manual`` (only the owner, in
  a browser, drives it) or ``none`` (it does not exist for us, at any price).
* ``quota_documented`` — the allowance the *provider* publishes, with the document
  it came from. Never a number we made up.
* ``needs`` — what has to be true locally for the route to work at all
  (``needs_any`` is the same, satisfied by any one entry, for tools that ship
  under two names).
* ``remote`` — the one question that can only be answered by reaching out, and
  which is therefore left *unchecked* until the owner asks for it.
* ``evidence`` — where the claim came from, so a future reader can re-check it.

Everything here was verified against the sources named on 2026-12-11 and is
repeated in ``docs/ZERO_COST_PROVIDER_PLAN.md``. Anything I could not confirm says
so in the row rather than pretending otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from lexbrief import policy

# The seven values ``providers.state`` may hold. The first is the absence of
# knowledge, not a status: it must render as "not checked", never as available.
UNCHECKED = "unchecked"
FREE_AND_AVAILABLE = "FREE_AND_AVAILABLE"
FREE_BUT_QUEUED = "FREE_BUT_QUEUED"
FREE_QUOTA_EXHAUSTED = "FREE_QUOTA_EXHAUSTED"
TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
MANUAL_BROWSER_REQUIRED = "MANUAL_BROWSER_REQUIRED"
UNSUPPORTED_OR_PAID = "UNSUPPORTED_OR_PAID"

STATES = (
    UNCHECKED,
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    FREE_QUOTA_EXHAUSTED,
    TEMPORARILY_UNAVAILABLE,
    MANUAL_BROWSER_REQUIRED,
    UNSUPPORTED_OR_PAID,
)

#: The only states that justify starting work.
AUTOMATIC_STATES = (FREE_AND_AVAILABLE,)
#: States where the work is kept in the queue instead of being lost.
QUEUED_STATES = (FREE_BUT_QUEUED, FREE_QUOTA_EXHAUSTED, TEMPORARILY_UNAVAILABLE)
#: States where the honest deliverable is a package plus a documented manual step.
UNSUPPORTED_STATES = (MANUAL_BROWSER_REQUIRED, UNSUPPORTED_OR_PAID)

STATE_MEANING = MappingProxyType(
    {
        UNCHECKED: "no real probe and no real call yet — not claimed to work",
        FREE_AND_AVAILABLE: "free, and a check or a call says it is usable now",
        FREE_BUT_QUEUED: "free but busy, gated or short on RAM — the job stays queued",
        FREE_QUOTA_EXHAUSTED: "free but today's allowance is spent; retried later",
        TEMPORARILY_UNAVAILABLE: "free but not reachable or not installed right now",
        MANUAL_BROWSER_REQUIRED: "the owner performs this step in a browser",
        UNSUPPORTED_OR_PAID: "not available to us: it costs money or is not offered",
    }
)

#: What ``providers.quota_reported`` holds when no provider has actually told us.
NOT_EXPOSED = "not exposed by provider"

COST_MODELS = ("local", "free", "free_account", "paid", "unverified", "none")
#: ``metered`` is the single paid route shape: a cloud model provider declared with
#: ``cost_model="paid"``, reachable only through capability ``cloud_model`` and only
#: after the gateway's price + FX + ledger gate. It can never be ``automatic``.
AUTOMATION_LEVELS = ("automatic", "manual", "none", "metered")

ZEROGPU_QUOTA = (
    "Hugging Face ZeroGPU: 5 GPU-minutes per day on a free account (no card, and a "
    "free account cannot buy more — usage simply stops), 2 minutes unauthenticated. "
    "Source: huggingface.co/docs/hub/spaces-zerogpu, read 2026-12-11. Shared by every "
    "image and clip made that day."
)


@dataclass(frozen=True)
class ProviderSpec:
    """One declared route. Immutable on purpose: the registry is a reference, not a
    scratchpad, and a runtime flip of ``cost_model`` would be the exact loophole the
    zero-cost rule is meant to close."""

    provider_id: str
    label: str
    capability: str
    cost_model: str
    automation: str
    detail: str = ""
    endpoint: str = ""
    licence: str = ""
    quota_documented: str = NOT_EXPOSED
    setup_hint: str = ""
    needs: tuple[str, ...] = ()
    needs_any: tuple[str, ...] = ()
    remote: tuple[str, ...] = ()
    evidence: str = ""

    @property
    def manual_only(self) -> bool:
        return self.automation in ("manual", "none")

    @property
    def uses_network(self) -> bool:
        return bool(self.endpoint)

    def as_dict(self) -> dict[str, object]:
        return {
            "provider_id": self.provider_id,
            "label": self.label,
            "capability": self.capability,
            "cost_model": self.cost_model,
            "automation": self.automation,
            "detail": self.detail,
            "endpoint": self.endpoint,
            "licence": self.licence,
            "quota_documented": self.quota_documented,
            "setup_hint": self.setup_hint,
            "needs": list(self.needs),
            "needs_any": list(self.needs_any),
            "remote": list(self.remote),
            "evidence": self.evidence,
            "manual_only": self.manual_only,
        }


CATALOGUE: tuple[ProviderSpec, ...] = (
    # -- language model -------------------------------------------------------
    ProviderSpec(
        provider_id="ollama",
        label="Ollama (local DeepSeek-R1)",
        capability="model",
        cost_model="local",
        automation="automatic",
        detail=(
            "The only inference route in this platform. One call at a time, loopback "
            "only, and a free-RAM floor that defers the call instead of thrashing."
        ),
        endpoint="",
        licence="Ollama MIT; the distilled R1 weights are MIT",
        quota_documented=NOT_EXPOSED,
        setup_hint="Start Ollama, then: ollama pull deepseek-r1:latest",
        needs=("service:ollama",),
        evidence="docs/HARDWARE_AUDIT.md and docs/MODEL_BENCHMARK_PLAN.md",
    ),
    # -- metered cloud model candidates (R1; candidate list, not a final pick) --
    # These are declared so the provider registry and the panel can show what the
    # metered path is allowed to reach. They are NOT free: their price lives in the
    # model_prices table, and the gateway refuses to call them without a price row,
    # a recorded FX rate, a vault credential and room below the ₹800 stop.
    ProviderSpec(
        provider_id="anthropic-cloud",
        label="Anthropic Messages API (Claude Haiku 5.5 candidate)",
        capability="cloud_model",
        cost_model="paid",
        automation="metered",
        detail=(
            "Metered cloud model candidate named in the 15 Dec 2026 research. Calls go "
            "only through the gateway's cloud path: policy guard on api.anthropic.com, "
            "price from model_prices, FX from LEXBRIEF_FX_INR_PER_USD, one budget_ledger "
            "row per answered call. No free tier is used for unpublished drafts."
        ),
        endpoint="https://api.anthropic.com/v1/messages",
        licence="Anthropic Commercial Terms; paid API content excluded from training by default",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Store the API key in the DPAPI vault, then set LEXBRIEF_MODEL_PROVIDER=anthropic, "
            "LEXBRIEF_CLOUD_MODEL=claude-haiku-5.5, LEXBRIEF_CLOUD_CREDENTIAL=<secret name>, "
            "LEXBRIEF_FX_INR_PER_USD=<rate>. Owner gate in docs/operations/OWNER_ACTIONS.md."
        ),
        evidence=(
            "DEEP_RESEARCH_AI_MODEL_MIGRATION.md §1.4; platform.claude.com/docs/en/about-claude/"
            "pricing read 2026-12-15; model_prices row prc_90ca8bcc8d211ecd"
        ),
    ),
    ProviderSpec(
        provider_id="openai-cloud",
        label="OpenAI Chat Completions API (GPT-6 Luna candidate)",
        capability="cloud_model",
        cost_model="paid",
        automation="metered",
        detail=(
            "Metered cloud model candidate named in the 15 Dec 2026 research. Same gate "
            "as anthropic-cloud: api.openai.com only through capability cloud_model, "
            "priced from model_prices, ledger row per answered call."
        ),
        endpoint="https://api.openai.com/v1/chat/completions",
        licence="OpenAI API terms; paid API data not used for training by default",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Store the API key in the DPAPI vault, then set LEXBRIEF_MODEL_PROVIDER=openai, "
            "LEXBRIEF_CLOUD_MODEL=gpt-6-luna, LEXBRIEF_CLOUD_CREDENTIAL=<secret name>, "
            "LEXBRIEF_FX_INR_PER_USD=<rate>. Owner gate in docs/operations/OWNER_ACTIONS.md."
        ),
        evidence=(
            "DEEP_RESEARCH_AI_MODEL_MIGRATION.md §1.4; developers.openai.com/api/docs/pricing "
            "read 2026-12-15; model_prices row prc_85e008d36fa71fb6"
        ),
    ),
    ProviderSpec(
        provider_id="google-cloud",
        label="Google Gemini API (Gemini 3.5 Flash-Lite candidate)",
        capability="cloud_model",
        cost_model="paid",
        automation="metered",
        detail=(
            "Metered cloud model candidate named in the 15 Dec 2026 research. Paid tier "
            "only: Google's free tier is documented as used to improve their products, so "
            "free-tier keys are not acceptable for drafts. Priced from model_prices."
        ),
        endpoint="https://generativelanguage.googleapis.com/v1beta/models",
        licence="Google Gemini API terms; paid-tier prompts not used to improve products",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Store the API key in the DPAPI vault, then set LEXBRIEF_MODEL_PROVIDER=google, "
            "LEXBRIEF_CLOUD_MODEL=gemini-3.5-flash-lite, LEXBRIEF_CLOUD_CREDENTIAL=<secret name>, "
            "LEXBRIEF_FX_INR_PER_USD=<rate>. Owner gate in docs/operations/OWNER_ACTIONS.md."
        ),
        evidence=(
            "DEEP_RESEARCH_AI_MODEL_MIGRATION.md §1.4; aistudio.google.com/docs/pricing "
            "read 2026-12-15; model_prices row prc_ecbdc805f18fca75"
        ),
    ),
    # -- images ---------------------------------------------------------------
    ProviderSpec(
        provider_id="local-graphics",
        label="Programmatic graphics (SVG cards rendered by local Chromium)",
        capability="image",
        cost_model="local",
        automation="automatic",
        detail=(
            "Headline cards, quote cards, charts, timelines, carousels and thumbnail "
            "layouts, drawn from real numbers in the brief and rasterised by the headless "
            "Chromium already on this machine. No account, no quota, no download at run "
            "time. Pillow is an acceptable substitute renderer but is not required."
        ),
        licence="Python standard library is PSF; the bundled Chromium is Apache-2.0/MIT",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Nothing to install if a Chromium build already sits under the Playwright "
            "browser cache. If the probe reports none, that download is an owner decision: "
            r".venv\Scripts\python.exe -m playwright install chromium"
        ),
        needs_any=("module:PIL", "browser:chromium"),
        evidence=(
            "lexbrief/creative/render.py probe() + measured 3 cards (1280x720, 1080x1080, "
            "1080x1920) written to PNG in 3.8 s at cost_inr 0.0, 2026-12-12"
        ),
    ),
    ProviderSpec(
        provider_id="hf-flux-schnell",
        label="FLUX.1 Schnell (public Hugging Face Space)",
        capability="image",
        cost_model="free_account",
        automation="automatic",
        detail=(
            "Text-to-image for featured images and thumbnail backgrounds, called on "
            "the Space's own documented API — never through api-inference or the "
            "router, which are the metered paths."
        ),
        endpoint="https://black-forest-labs-flux-1-schnell.hf.space",
        licence="FLUX.1 Schnell Apache-2.0; outputs may be used commercially",
        quota_documented=ZEROGPU_QUOTA,
        setup_hint=(
            "Create a free Hugging Face account (no card), make a read token, and put "
            "its name in HF_TOKEN. The token is never stored in the database."
        ),
        needs=("env:HF_TOKEN",),
        remote=("space:black-forest-labs/FLUX.1-schnell",),
        evidence="Observed from this machine on 2026-12-12: the Space's own "
        "GET /gradio_api/info answered one named endpoint /infer with parameters "
        "prompt, seed (0–2147483647), randomize_seed, width and height (256–2048) and "
        "num_inference_steps (1–50); GET /config answered Gradio 5.43.1, protocol "
        "sse_v3, queue enabled; the hub metadata for black-forest-labs/FLUX.1-schnell "
        "answered license=apache-2.0. Quota wording from "
        "huggingface.co/docs/hub/spaces-zerogpu. No image call has been made yet: "
        "there is no HF_TOKEN on this machine.",
    ),
    ProviderSpec(
        provider_id="perchance",
        label="Perchance image generator (browser only)",
        capability="image",
        cost_model="free",
        automation="manual",
        detail=(
            "Automated access is blocked here: six attempts on one Instagram pack all "
            "stopped at a human check and the pack is still image_failed. The route "
            "stays available as an owner-driven browser step, which the terms permit, "
            "and it is being replaced by the two rows above."
        ),
        endpoint="https://perchance.org/ai-text-to-image-generator",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Open the page yourself, paste the prompt the app prepared, save the file "
            "into the item's incoming folder. No code path calls it automatically."
        ),
        needs=("manual:perchance",),
        evidence="data/social pack history; perchance.org terms could not be fetched "
        "from this machine (HTTP 403), so its wording is UNVERIFIED",
    ),
    # -- video ----------------------------------------------------------------
    ProviderSpec(
        provider_id="local-video-model",
        label="Local text-to-video model",
        capability="video",
        cost_model="none",
        automation="none",
        detail=(
            "Not possible on this hardware and not pretended about: the smallest "
            "open text-to-video model needs 8.19 GB of VRAM, and this laptop has an "
            "iGPU sharing 8 GB of RAM. Video here is assembled from rendered scenes."
        ),
        quota_documented=NOT_EXPOSED,
        setup_hint="No setup makes this work on a 2-core 8 GB laptop.",
        evidence="Wan2.1-T2V-1.3B requirements, checked 2026-12-11",
    ),
    ProviderSpec(
        provider_id="ffmpeg",
        label="FFmpeg (local assembly, Quick Sync)",
        capability="video",
        cost_model="local",
        automation="automatic",
        detail=(
            "Turns rendered scenes plus narration into an MP4. h264_qsv offloads the "
            "encode to the HD 620 so two CPU cores are not doing software x264."
        ),
        licence="LGPL-2.1+ for a default build",
        quota_documented=NOT_EXPOSED,
        setup_hint=(
            "Not installed. Downloading a static Windows build (gyan.dev or BtbN) "
            "needs the owner's approval; neither source is verified as authoritative."
        ),
        needs=("binary:ffmpeg",),
        evidence="trac.ffmpeg.org/wiki/Hardware/QuickSync and ffmpeg.org/legal.html, "
        "read 2026-12-11",
    ),
    ProviderSpec(
        provider_id="hf-ltx-2-3",
        label="LTX-2.3 (public Hugging Face Space)",
        capability="video",
        cost_model="free_account",
        automation="automatic",
        detail=(
            "An opportunistic add-on for one or two hero scenes. One short clip can "
            "consume the day's whole GPU allowance, so a render never depends on it."
        ),
        endpoint="https://lightricks-ltx-2-3.hf.space",
        licence="LTX-2 community licence: free commercial use under $10M annual revenue",
        quota_documented=ZEROGPU_QUOTA,
        setup_hint="Same free Hugging Face read token as the image Space.",
        needs=("env:HF_TOKEN",),
        remote=("space:Lightricks/LTX-2-3",),
        evidence="github.com/Lightricks/LTX-2 and its LICENSE-2_x, read 2026-12-11. "
        "The Space slug is derived from that repo name and is not independently "
        "verified; --remote is what settles it.",
    ),
    # -- speech ---------------------------------------------------------------
    ProviderSpec(
        provider_id="piper",
        label="Piper TTS (local)",
        capability="tts",
        cost_model="local",
        automation="automatic",
        detail="Narration rendered on this CPU. Voices are limited to the ones Piper "
        "lists as commercially usable, because the engine grants no licence over them.",
        licence="Engine GPL-3.0; each voice carries its own licence",
        quota_documented=NOT_EXPOSED,
        setup_hint="Not installed. The owner approves the build and the voice choice.",
        needs=("binary:piper",),
        evidence="github.com/OHF-Voice/piper1-gpl, read 2026-12-11",
    ),
    ProviderSpec(
        provider_id="whisper-cpp",
        label="whisper.cpp (local transcription)",
        capability="asr",
        cost_model="local",
        automation="automatic",
        detail="Subtitles and re-verification of what was actually said. The 'small' "
        "model is the one that fits this machine (~852 MB resident).",
        licence="MIT (engine); model licences are per-checkpoint",
        quota_documented=NOT_EXPOSED,
        setup_hint="Not installed. ggml-org/whisper.cpp build, plus a small model file.",
        needs_any=("binary:whisper-cli", "binary:whisper-cpp"),
        evidence="github.com/ggml-org/whisper.cpp, read 2026-12-11",
    ),
    # -- publishing -----------------------------------------------------------
    ProviderSpec(
        provider_id="website-deploy",
        label="Website deploy hook",
        capability="publish",
        cost_model="free",
        automation="automatic",
        detail=(
            "The existing post-approval deploy hook. It runs whatever "
            "LEXBRIEF_DEPLOY_MODE says; 'none' means the export simply stays on disk."
        ),
        licence="Cloudflare Pages free tier: 500 builds per month, 1 concurrent",
        quota_documented="500 builds/month on the free tier, 1 concurrent "
        "(developers.cloudflare.com/pages/platform/limits/, read 2026-12-11)",
        setup_hint="Set LEXBRIEF_DEPLOY_MODE to git, netlify or custom (or leave none).",
        needs=("deploy:configured",),
        evidence="lexbrief/deploy.py",
    ),
    ProviderSpec(
        provider_id="youtube-upload",
        label="YouTube Data API v3 upload",
        capability="publish",
        cost_model="free_account",
        automation="automatic",
        detail=(
            "Upload is ~100 units per video inside a 10,000 unit/day quota, and an "
            "unverified project may publish public or unlisted videos. Credentials "
            "come from the owner's own free OAuth client."
        ),
        endpoint="https://www.googleapis.com",
        quota_documented="10,000 units/day, upload ~100 units per video after the "
        "2025-12-04 change (developers.google.com/youtube/data, read 2026-12-11)",
        setup_hint="Create a Google Cloud OAuth client and point "
        "LEXBRIEF_YT_CREDENTIALS at its JSON file.",
        needs=("env:LEXBRIEF_YT_CREDENTIALS",),
        evidence="docs/ZERO_COST_PROVIDER_PLAN.md section 6",
    ),
    ProviderSpec(
        provider_id="instagram-graph",
        label="Instagram Content Publishing API",
        capability="publish",
        cost_model="free_account",
        automation="manual",
        detail=(
            "Needs an Instagram professional account, Advanced Access review, and — "
            "the binding one — media already on a publicly reachable URL, so it can "
            "only run after the website deploy. Today the deliverable is the "
            "ready-to-post folder plus the owner's tap."
        ),
        endpoint="https://graph.instagram.com",
        quota_documented="100 API-published posts per rolling 24 hours "
        "(developers.facebook.com Instagram content publishing, read 2026-12-11)",
        setup_hint="Upgrade the account, get the app reviewed, and deploy the site "
        "first. Until then this row stays manual.",
        needs=("manual:instagram",),
        evidence="docs/ZERO_COST_PROVIDER_PLAN.md section 6",
    ),
    ProviderSpec(
        provider_id="linkedin",
        label="LinkedIn API posting",
        capability="publish",
        cost_model="none",
        automation="none",
        detail=(
            "Not obtainable: the Community Management API review is limited to "
            "registered legal organisations with a business email and a verified Page. "
            "The honest output is a ready-to-post package and the manual step, which "
            "is what the panel already builds."
        ),
        quota_documented=NOT_EXPOSED,
        setup_hint="No individual setup exists. Keep using the ready-to-post package.",
        evidence="learn.microsoft.com LinkedIn community-management-app-review, "
        "read 2026-12-11",
    ),
    ProviderSpec(
        provider_id="newsletter",
        label="beehiiv newsletter API",
        capability="publish",
        cost_model="unverified",
        automation="none",
        detail=(
            "The free tier is $0 with no card and 2,500 subscribers, but whether it "
            "includes REST API access is unverified, so no code is written against it "
            "until that is confirmed. The existing RSS feed covers distribution today."
        ),
        quota_documented="2,500 subscribers, unlimited sends on the free tier; API "
        "access on that tier unverified",
        setup_hint="Confirm API access on the free plan before this row is enabled.",
        evidence="docs/ZERO_COST_PROVIDER_PLAN.md section 6",
    ),
    # -- analytics ------------------------------------------------------------
    ProviderSpec(
        provider_id="search-console",
        label="Google Search Console API",
        capability="analytics",
        cost_model="free_account",
        automation="automatic",
        detail=(
            "The only real source for impressions, clicks, CTR and queries. Until it "
            "is connected, no keyword volume or ranking number appears anywhere in "
            "this platform."
        ),
        endpoint="https://www.googleapis.com",
        quota_documented="Search Analytics 1,200 queries/minute and 30M/day; URL "
        "inspection 2,000/day/site (developers.google.com/webmaster-tools/limits, "
        "read 2026-12-11)",
        setup_hint="Verify the property, create an OAuth client, point "
        "LEXBRIEF_GSC_CREDENTIALS at it.",
        needs=("env:LEXBRIEF_GSC_CREDENTIALS",),
        evidence="docs/ZERO_COST_PROVIDER_PLAN.md section 6",
    ),
    ProviderSpec(
        provider_id="local-analytics",
        label="This database (real row counts)",
        capability="analytics",
        cost_model="local",
        automation="automatic",
        detail=(
            "Counts of articles, events, briefs, runs, approvals and packs that "
            "actually happened. Always available, and the only analytics source "
            "before Search Console exists."
        ),
        quota_documented=NOT_EXPOSED,
        needs=(),
        evidence="lexbrief/storage/repo.py",
    ),
)

_INDEX = {spec.provider_id: spec for spec in CATALOGUE}


def spec_for(provider_id: str) -> ProviderSpec:
    """The declared spec for ``provider_id``; raises rather than inventing one."""
    try:
        return _INDEX[str(provider_id)]
    except KeyError:
        raise LookupError(
            f"'{provider_id}' is not a declared provider. Add it to "
            f"lexbrief/providers/catalogue.py with its source, do not call it from "
            "an adapter."
        ) from None


def by_capability(capability: str) -> tuple[ProviderSpec, ...]:
    return tuple(spec for spec in CATALOGUE if spec.capability == capability)


def declared_ids() -> tuple[str, ...]:
    return tuple(spec.provider_id for spec in CATALOGUE)


def validate() -> list[str]:
    """Problems in the catalogue itself. Empty means every row is usable as declared.

    This runs in a test, so a row that points at a metered host, reuses an id, or
    claims an automation level policy would refuse is caught at commit time rather
    than the first time an adapter trusts it.
    """
    problems: list[str] = []
    seen: set[str] = set()
    for spec in CATALOGUE:
        if spec.provider_id in seen:
            problems.append(f"duplicate provider_id: {spec.provider_id}")
        seen.add(spec.provider_id)
        if not spec.provider_id or not spec.label:
            problems.append(f"{spec.provider_id}: id and label are required")
        if spec.capability not in policy.CAPABILITIES:
            problems.append(
                f"{spec.provider_id}: capability '{spec.capability}' is not a policy "
                f"capability {policy.CAPABILITIES}"
            )
        if spec.cost_model not in COST_MODELS:
            problems.append(f"{spec.provider_id}: unknown cost_model '{spec.cost_model}'")
        if spec.automation not in AUTOMATION_LEVELS:
            problems.append(
                f"{spec.provider_id}: unknown automation '{spec.automation}'"
            )
        if not spec.detail:
            problems.append(f"{spec.provider_id}: no detail — a row nobody can read")
        if not spec.evidence:
            problems.append(f"{spec.provider_id}: no evidence for its claims")
        if spec.automation == "automatic":
            # Anything code may call has to survive the policy guard, or the
            # registry is advertising a route the engine will refuse.
            if spec.uses_network:
                try:
                    policy.guard(spec.endpoint, capability=spec.capability,
                                 provider=spec.provider_id)
                except policy.PolicyViolation as exc:
                    problems.append(f"{spec.provider_id}: policy refuses its endpoint: {exc}")
            if spec.provider_id in policy.MANUAL_ONLY_PROVIDERS:
                problems.append(
                    f"{spec.provider_id}: policy marks it manual-only, so automation "
                    "must not be 'automatic'"
                )
            if spec.cost_model == "paid":
                problems.append(
                    f"{spec.provider_id}: a paid provider cannot be automatic under a "
                    f"{policy.BUDGET_INR:.0f} INR budget"
                )
            if not spec.quota_documented:
                problems.append(
                    f"{spec.provider_id}: quota field is empty; say "
                    f"'{NOT_EXPOSED}' when no provider reports one"
                )
        if spec.quota_documented and spec.quota_documented != NOT_EXPOSED:
            if "read 2026" not in spec.quota_documented and "unverified" not in spec.quota_documented.lower():
                problems.append(
                    f"{spec.provider_id}: a stated allowance needs its source and date"
                )
        if spec.automation == "metered":
            vendor = next(
                (key for key, pid in policy.CLOUD_PROVIDER_IDS.items() if pid == spec.provider_id),
                "",
            )
            if not vendor:
                problems.append(
                    f"{spec.provider_id}: metered automation needs a policy.CLOUD_PROVIDER_IDS entry"
                )
            if spec.capability != "cloud_model":
                problems.append(
                    f"{spec.provider_id}: a metered provider must use capability 'cloud_model'"
                )
            if spec.cost_model != "paid":
                problems.append(
                    f"{spec.provider_id}: a metered provider must declare cost_model 'paid'"
                )
            if not spec.endpoint:
                problems.append(f"{spec.provider_id}: a metered provider needs its endpoint")
            elif vendor:
                try:
                    policy.guard(
                        spec.endpoint, capability="cloud_model", provider=vendor
                    )
                except policy.PolicyViolation as exc:
                    problems.append(f"{spec.provider_id}: policy refuses its endpoint: {exc}")
            if not spec.quota_documented:
                problems.append(
                    f"{spec.provider_id}: quota field is empty; say "
                    f"'{NOT_EXPOSED}' when no provider reports one"
                )
    for provider in policy.MANUAL_ONLY_PROVIDERS:
        if provider in _INDEX and _INDEX[provider].automation == "automatic":
            problems.append(f"{provider}: manual-only provider is declared automatic")
    return problems
