"""The zero-cost rule, expressed as code instead of as a comment.

The owner's constraint is absolute: no rupee may be spent on inference, images,
video, speech, transcription, rendering or hosting, and no paid route may exist
as a fallback. A flag someone can flip is not a constraint, so this module is
written so that flipping is meaningless:

* :data:`FLAGS` is a read-only mapping and every value is ``False``. Nothing in
  the codebase reads an environment variable to change it, so there is no
  ``ALLOW_PAID_AI=true`` that works.
* Outbound access is **deny by default**. :func:`guard_url` raises
  :class:`PolicyViolation` unless the host appears in the allow-list for the
  specific capability being used.
* Hosts that are known to be metered per request are blocked even if a future
  allow-list edit would let the capability through. That is the "paid fallback is
  structurally impossible" rule: an adapter cannot quietly try the free route and
  then fall through to a paid one, because the paid one raises here.
* A cost greater than zero is a bug, not a value. :func:`assert_free` is what the
  provider layer calls before and after a request, and the database carries
  ``CHECK (cost_inr = 0)`` so a recorded cost cannot even be written.

When a free route is unavailable, the correct outcome is ``DEFERRED`` — try again
later, or hand the owner a ready-to-run manual step. Never a paid call.
"""

from __future__ import annotations

import ipaddress
from types import MappingProxyType
from urllib.parse import urlsplit

BUDGET_INR = 0.0

# Every one of these is False and stays False. Kept as a mapping so the panel can
# render the same list the engine enforces, rather than a second hand-written one.
FLAGS = MappingProxyType(
    {
        "AI_BUDGET_INR": BUDGET_INR,
        "ALLOW_PAID_AI": False,
        "ALLOW_PAID_INFERENCE": False,
        "ALLOW_PAID_IMAGE_GENERATION": False,
        "ALLOW_PAID_VIDEO_GENERATION": False,
        "ALLOW_PAID_TTS": False,
        "ALLOW_PAID_TRANSCRIPTION": False,
        "ALLOW_PAID_RENDERING": False,
        "ALLOW_AUTO_BILLING": False,
        "ALLOW_CREDIT_PURCHASE": False,
        "ALLOW_PAID_FALLBACK": False,
        "ALLOW_GPU_RENTAL": False,
    }
)

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})

# The 13 registered news sources, bare and www forms, because publishers redirect.
NEWS_HOSTS = frozenset(
    {
        "barandbench.com",
        "blog.google",
        "business-standard.com",
        "huggingface.co",
        "inc42.com",
        "indiankanoon.org",
        "livelaw.in",
        "livemint.com",
        "openai.com",
        "rbi.org.in",
        "sebi.gov.in",
        "techcrunch.com",
        "yourstory.com",
    }
)

# Hugging Face Spaces are reachable through a documented Gradio client on a free
# account. ``*.hf.space`` is the hosted Space domain.
FREE_GENERATION_HOSTS = frozenset({"hf.space", "huggingface.co"})

# Perchance has no working public API and its page is behind a human check, so it
# stays reachable for the *manual browser step* the owner performs, but never for
# automated generation. See ``MANUAL_ONLY_PROVIDERS``.
MANUAL_BROWSER_HOSTS = frozenset({"perchance.org"})

# Platform APIs that are documented, free to call, and require the owner's own
# (free) credentials. LinkedIn is deliberately absent: the Community Management
# APIs are limited to registered organisations, so the honest outcome there is a
# ready-to-post package rather than a call.
#
# Each host was read off the vendor's own reference, not assumed:
#   youtube.googleapis.com — the URI printed on the videos.insert / thumbnails.set pages
#   oauth2.googleapis.com — the token endpoint named in the YouTube authentication guide
#   www.googleapis.com — the discovery-hosted APIs (YouTube metadata, and Search Console in phase 7)
#   graph.instagram.com / graph.facebook.com — the two Graph hosts that serve /media_publish
#   pages.dev — the owner's own deployed site, read back to verify a publish
#
# ``api.cloudflare.com`` was here on 2026-12-12 and is deliberately gone. Cloudflare's Pages
# documentation describes direct upload as "Wrangler or drag and drop" and offers no REST API for
# it (developers.cloudflare.com/pages/get-started/direct-upload/, read 2026-12-12): the upload
# endpoints exist only as the internals of the vendor's CLI. Calling them from LexBrief would mean
# reverse-engineering an undocumented interface, so the website channel runs the documented
# command instead and this list keeps only hosts the code actually calls.
#
# Nothing here opens a route that costs money: every one is the free tier of a service the owner
# has to create an account for by hand.
PUBLISH_HOSTS = frozenset(
    {
        "graph.facebook.com",
        "graph.instagram.com",
        "oauth2.googleapis.com",
        "pages.dev",
        "www.googleapis.com",
        "youtube.googleapis.com",
    }
)
# ``oauth2.googleapis.com`` joined on 2026-12-12 for phase 7, and the reason is the same one
# PUBLISH_HOSTS already gives for it: a Search Console call runs on an access token that expires in
# an hour, so the only way the adapter can answer "give me last week" without the owner re-approval
# every morning is to refresh it at the endpoint named in the credential file's own ``token_uri`` —
# which is ``https://oauth2.googleapis.com/token`` unless the file says otherwise
# (:data:`lexbrief.distribute.credentials.GOOGLE_TOKEN_URI`). Token refresh is a free, un-metered
# call to Google's own OAuth host, and it is read-only: it cannot create content, cannot publish,
# and cannot spend. A refresh POST is also the one request this capability has to make to a host
# other than the API it is querying, so leaving the host out would not forbid the call so much as
# make it impossible to grant honestly. The path is still screened by ``billing_shaped`` below, and
# a credential file that points ``token_uri`` somewhere else is refused by that screen rather than
# followed.
ANALYTICS_HOSTS = frozenset({"oauth2.googleapis.com", "www.googleapis.com"})

# Metered or billing-gated hosts. Listed even where a capability would not reach
# them, so an allow-list edit cannot accidentally open a paid endpoint.
BLOCKED_HOSTS = frozenset(
    {
        "api.openai.com",
        "api.anthropic.com",
        "api.cohere.com",
        "api.groq.com",
        "api.together.xyz",
        "api.deepinfra.com",
        "api.runwayml.com",
        "api.lumalabs.ai",
        "api.krea.ai",
        "api.fireworks.ai",
        "api.elevenlabs.io",
        "api.hume.ai",
        "api.replicate.com",
        "fal.run",
        "run.fal.media",
        "openai.azure.com",
        "inference.googleapis.com",
        "generativelanguage.googleapis.com",
        "api-inference.huggingface.co",
        "router.huggingface.co",
        "endpoints.huggingface.co",
        "api.stripe.com",
        "paypal.com",
    }
)

# Substrings that mark a URL or credential as billing-shaped regardless of host.
BILLING_MARKERS = (
    "billing",
    "subscribe",
    "checkout",
    "credit",
    "wallet",
    "payment",
    "invoice",
    "pay-as-you-go",
    "usage_based",
    "top-up",
)

CAPABILITIES = (
    "news",
    "model",
    "image",
    "video",
    "tts",
    "asr",
    "publish",
    "analytics",
    "manual",
)

_ALLOW_LISTS: dict[str, frozenset[str]] = {
    "news": NEWS_HOSTS,
    "model": LOCAL_HOSTS,
    "image": FREE_GENERATION_HOSTS,
    "video": FREE_GENERATION_HOSTS,
    "tts": LOCAL_HOSTS,
    "asr": LOCAL_HOSTS,
    "publish": PUBLISH_HOSTS,
    "analytics": ANALYTICS_HOSTS,
    "manual": MANUAL_BROWSER_HOSTS,
}

# Providers the owner must drive by hand, whatever a config file claims.
MANUAL_ONLY_PROVIDERS = frozenset({"perchance"})

_REASON = {
    "news": "registered source, read-only ingestion",
    "model": "local Ollama only; never exposed beyond loopback",
    "image": "free Hugging Face Space API",
    "video": "free Hugging Face Space API",
    "tts": "local Piper process",
    "asr": "local whisper.cpp process",
    "publish": "official platform API with the owner's own free credentials",
    "analytics": "official Search Console API",
    "manual": "browser step performed by the owner, never automated",
}


class PolicyViolation(RuntimeError):
    """A request that would cost money, reach a metered host, or evade a quota."""


def _host_matches(host: str, allowed: frozenset[str]) -> bool:
    if host in allowed:
        return True
    return any(host.endswith(f".{name}") for name in allowed)


def _is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def allowed_hosts(capability: str) -> frozenset[str]:
    """The exact host set a capability may reach."""
    try:
        return _ALLOW_LISTS[capability]
    except KeyError:
        raise PolicyViolation(f"unknown capability: {capability}") from None


def is_blocked(host: str) -> bool:
    return _host_matches(host, BLOCKED_HOSTS) or host in BLOCKED_HOSTS


def billing_shaped(value: str) -> bool:
    """Whether a URL, path or credential name looks like it is about to cost money."""
    text = str(value or "").lower()
    return any(marker in text for marker in BILLING_MARKERS)


def guard(
    url: str,
    *,
    capability: str = "news",
    provider: str = "",
    method: str = "GET",
) -> str:
    """Return ``url`` if the policy permits the call, otherwise raise.

    Every network adapter calls this immediately before issuing a request. The
    checks run in a fixed order so the reason in the exception is always the
    strictest one that applies.
    """
    parts = urlsplit(str(url))
    if parts.scheme not in ("http", "https"):
        raise PolicyViolation(f"{url}: only http(s) requests are permitted")
    host = (parts.hostname or "").lower()
    if not host:
        raise PolicyViolation(f"{url}: no hostname")
    if capability not in _ALLOW_LISTS:
        raise PolicyViolation(f"unknown capability: {capability}")
    if is_blocked(host):
        raise PolicyViolation(
            f"{url}: {host} is a metered or billing-gated host; the budget is "
            f"{BUDGET_INR:.0f} INR, so this call is refused"
        )
    if billing_shaped(parts.path) or billing_shaped(parts.query):
        raise PolicyViolation(
            f"{url}: the path looks billing-related, which the zero-cost rule forbids"
        )
    if capability == "model" and not _is_loopback(host):
        raise PolicyViolation(
            f"{url}: model inference must stay on loopback; Ollama must never be "
            "reachable beyond this machine"
        )
    if not _host_matches(host, _ALLOW_LISTS[capability]):
        raise PolicyViolation(
            f"{url}: {host} is not on the allow-list for capability "
            f"'{capability}' ({_REASON[capability]}); refusing rather than guessing"
        )
    if provider and provider in MANUAL_ONLY_PROVIDERS:
        raise PolicyViolation(
            f"{provider} is manual-only: the owner drives the browser step, so an "
            "automated request is not permitted"
        )
    return url


def automatic_generation_allowed(provider: str) -> bool:
    """Whether a provider may be called by code at all."""
    return str(provider or "") not in MANUAL_ONLY_PROVIDERS


def assert_free(cost_inr: object, *, provider: str = "") -> None:
    """Reject any non-zero cost, including a rounding error the size of a paisa."""
    try:
        amount = float(cost_inr or 0.0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise PolicyViolation(f"{provider or 'provider'}: cost {cost_inr!r} is not a number") from None
    if amount != 0.0:
        raise PolicyViolation(
            f"{provider or 'provider'} reported a cost of {amount} INR; the budget "
            "is 0, so the result must be discarded"
        )


def require_credentials_note(provider: str, hint: str) -> str:
    """Return the exact setup text shown when a free API needs the owner's account.

    Credentials are never invented or fetched: a missing one is a documented gap.
    """
    return f"{provider}: {hint}"


def report(extra_hosts: dict[str, list[str]] | None = None) -> dict[str, object]:
    """Everything the panel needs to show the policy honestly."""
    return {
        "budget_inr": BUDGET_INR,
        "flags": dict(FLAGS),
        "flags_editable": False,
        "capabilities": [
            {
                "capability": name,
                "reason": _REASON[name],
                "hosts": sorted(_ALLOW_LISTS[name]),
                "extra_hosts": sorted((extra_hosts or {}).get(name, [])),
            }
            for name in CAPABILITIES
        ],
        "blocked_hosts": sorted(BLOCKED_HOSTS),
        "manual_only_providers": sorted(MANUAL_ONLY_PROVIDERS),
        "outcome_when_unavailable": "DEFERRED",
    }
