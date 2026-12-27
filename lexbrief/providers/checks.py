"""Probes that turn a declared provider into an *observed* state.

Nothing in here guesses. Each probe answers one narrow question about this
machine — is the binary on PATH, is the module importable, is the environment
variable set, did the local server answer — and returns the observation itself so
the panel can show how it knows. When a question cannot be answered without
contacting the outside world, the answer is :data:`UNCHECKED` until the owner asks
for it with ``--remote``; a provider that has not been observed is not "available".

The probes are injectable (:class:`ProbeEnvironment`) for exactly one reason: a test
that depends on whether the developer's laptop has FFmpeg is not a test. Every
function takes an environment, and the defaults are the real ones.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from lexbrief import policy
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    MANUAL_BROWSER_REQUIRED,
    NOT_EXPOSED,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
    ProviderSpec,
)
from lexbrief.sysinfo import system_memory, utc_now


@dataclass(frozen=True)
class RemoteProbe:
    """What one unauthenticated request to an external route actually returned."""

    url: str
    ok: bool
    status: int = 0
    detail: str = ""
    quota_reported: str = NOT_EXPOSED


@dataclass
class Observation:
    """A single probe result, with the question that produced it."""

    question: str
    answer: str
    missing: bool = False
    blocking: bool = True
    note: str = ""


@dataclass
class CheckResult:
    provider_id: str
    state: str
    detail: str
    quota_reported: str = NOT_EXPOSED
    evidence: str = ""
    checked_at: str = field(default_factory=utc_now)
    setup_hint: str = ""

    @property
    def usable(self) -> bool:
        return self.state == FREE_AND_AVAILABLE

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "state": self.state,
            "detail": self.detail,
            "quota_reported": self.quota_reported,
            "evidence": self.evidence,
            "checked_at": self.checked_at,
            "setup_hint": self.setup_hint,
        }


@dataclass
class ProbeEnvironment:
    """Everything a probe is allowed to look at. Replace any field in a test."""

    which: Callable[[str], str | None] = shutil.which
    module_found: Callable[[str], bool] = lambda name: importlib.util.find_spec(name) is not None
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    ollama_status: Callable[[], dict[str, Any]] = lambda: {}
    browser_status: Callable[[], dict[str, Any]] = lambda: {}
    available_mb: Callable[[], float | None] = lambda: system_memory().get("available_mb")
    deploy_mode: Callable[[], str] = lambda: "none"
    min_free_mb: int = 0
    remote: Callable[..., RemoteProbe] | None = None
    clock: Callable[[], str] = utc_now

    @classmethod
    def for_settings(cls, settings: Any) -> "ProbeEnvironment":
        """The real environment, wired to one :class:`~lexbrief.config.Settings`."""
        from lexbrief.ai import client as ai_client
        from lexbrief.creative import render as graphics

        def browser() -> dict[str, Any]:
            """The local rendering engine, as a capability answer rather than a claim."""
            try:
                return dict(graphics.probe(settings=settings) or {})
            except Exception as exc:  # a missing browser is a fact, never a crash
                return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}

        def status() -> dict[str, Any]:
            try:
                return ai_client.server_status(
                    settings.ollama_base_url, settings.model, timeout=4.0
                )
            except policy.PolicyViolation as exc:  # loopback rule is code, not config
                return {"reachable": False, "error": str(exc), "model_installed": False}
            except Exception as exc:  # a dead server is a fact, not a crash
                return {
                    "reachable": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "model_installed": False,
                }

        return cls(
            ollama_status=status,
            browser_status=browser,
            min_free_mb=int(settings.min_free_ram_mb),
            deploy_mode=lambda: settings.deploy_mode or "none",
            # Attached, but only ever called when a caller passes allow_network.
            remote=default_remote,
        )


def _space_url(spec: ProviderSpec, repo: str) -> str:
    owner, _, name = repo.partition("/")
    slug = f"{owner}-{name}".lower().replace("_", "-").replace(".", "-")
    return (spec.endpoint or f"https://{slug}.hf.space").rstrip("/")


def _env_present(env: ProbeEnvironment, name: str) -> Observation:
    value = str(env.environ.get(name, "") or "").strip()
    # Presence only. A token's value never enters a log, a row or a report.
    return Observation(
        question=f"environment variable {name}",
        answer="set" if value else "not set",
        missing=not value,
        note="" if value else f"export {name}=… (the value is never stored by LexBrief)",
    )


def _binary(env: ProbeEnvironment, name: str) -> Observation:
    path = env.which(name)
    return Observation(
        question=f"executable {name} on PATH",
        answer=str(path) if path else "not found",
        missing=path is None,
    )


def _module(env: ProbeEnvironment, name: str) -> Observation:
    found = bool(env.module_found(name))
    return Observation(
        question=f"python module {name} in this venv",
        answer="importable" if found else "not installed",
        missing=not found,
    )


def _probe_one(env: ProbeEnvironment, probe: str) -> Observation:
    kind, _, target = probe.partition(":")
    if kind == "binary":
        return _binary(env, target)
    if kind == "module":
        return _module(env, target)
    if kind == "env":
        return _env_present(env, target)
    if kind == "deploy":
        mode = str(env.deploy_mode() or "none").strip().lower()
        return Observation(
            question="LEXBRIEF_DEPLOY_MODE",
            answer=mode,
            missing=mode in ("", "none"),
            note="the export is on disk either way; only the upload is missing",
        )
    if kind == "browser":
        # A renderer is a local capability, like a binary — but it is not on PATH, so it
        # answers through creative.render.probe() instead of shutil.which().
        status = dict(env.browser_status() or {})
        available = bool(status.get("available"))
        detail = str(status.get("reason") or "")
        return Observation(
            question="a local headless renderer for SVG cards",
            answer=str(status.get("browser_exe") or "")
            if available
            else f"not available ({detail or 'no Chromium build found'})",
            missing=not available,
            note="" if available else "playwright install chromium — an owner decision",
        )
    if kind == "manual":
        return Observation(
            question="owner-driven step",
            answer=f"manual:{target}",
            missing=False,
            blocking=False,
        )
    if kind.startswith("service:"):
        status = dict(env.ollama_status() or {})
        reachable = bool(status.get("reachable"))
        installed = bool(status.get("model_installed"))
        detail = str(status.get("error") or "")
        answer = "answering" if reachable else f"not reachable ({detail or 'no answer'})"
        if reachable and not installed:
            answer = "answering, but the fixed model is not installed"
        return Observation(
            question=str(status.get("base_url") or "local model server"),
            answer=answer,
            missing=not reachable or not installed,
            note=detail[:200],
        )
    return Observation(
        question=probe,
        answer="unknown probe type — treated as unmet",
        missing=True,
        note="fix lexbrief/providers/catalogue.py",
        blocking=True,
    )


def _ollama_state(
    spec: ProviderSpec, env: ProbeEnvironment, observations: list[Observation]
) -> CheckResult:
    status = dict(env.ollama_status() or {})
    base = str(status.get("base_url") or "the local model server")
    evidence = "; ".join(f"{item.question} -> {item.answer}" for item in observations)
    if not status.get("reachable"):
        return CheckResult(
            spec.provider_id,
            TEMPORARILY_UNAVAILABLE,
            f"{base} did not answer, so no model call can be made. "
            f"{status.get('error') or ''}".strip(),
            evidence=evidence,
            setup_hint=spec.setup_hint,
        )
    if not status.get("model_installed"):
        return CheckResult(
            spec.provider_id,
            TEMPORARILY_UNAVAILABLE,
            f"{base} is up but {status.get('model')} is not installed. Models are "
            "never downloaded automatically.",
            evidence=evidence,
            setup_hint=spec.setup_hint,
        )
    free = env.available_mb()
    floor = max(0, int(env.min_free_mb))
    if free is not None and floor and free < floor:
        return CheckResult(
            spec.provider_id,
            FREE_BUT_QUEUED,
            f"{round(free)} MB free, below the {floor} MB floor: the call is deferred "
            "rather than started. Nothing is lost; the queue keeps it.",
            evidence=evidence,
            setup_hint="close other processes, or wait for the queue",
        )
    installed = status.get("installed_models") or []
    free_text = f"{round(free)} MB free" if free is not None else "RAM unknown on this platform"
    return CheckResult(
        spec.provider_id,
        FREE_AND_AVAILABLE,
        f"{base} is answering with {len(installed)} model(s) installed; {free_text}. "
        "One call at a time, ₹0.",
        evidence=evidence,
        setup_hint=spec.setup_hint,
    )


def check_provider(
    spec: ProviderSpec,
    env: ProbeEnvironment | None = None,
    *,
    allow_network: bool = False,
) -> CheckResult:
    """The observed state of one provider, derived only from what was measured."""
    environment = env or ProbeEnvironment()
    stamp = environment.clock()

    if spec.automation == "none":
        return CheckResult(
            spec.provider_id,
            UNSUPPORTED_OR_PAID,
            spec.detail,
            evidence=spec.evidence,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )
    if spec.automation == "manual":
        return CheckResult(
            spec.provider_id,
            MANUAL_BROWSER_REQUIRED,
            spec.detail,
            evidence=spec.evidence,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )
    if spec.automation == "metered":
        # A metered model route is not "available because unprobed": its admissibility
        # is decided per call by the gateway's price + FX + credential + ledger gate.
        # A free probe cannot answer that, so the honest state stays unchecked until a
        # real call records its outcome.
        return CheckResult(
            spec.provider_id,
            UNCHECKED,
            f"{spec.detail} Metered route: availability is decided per call by the "
            "gateway price/FX/credential/budget gate, not by a free probe.",
            evidence=spec.evidence,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )

    if spec.provider_id == "ollama":
        observations = [_probe_one(environment, probe) for probe in spec.needs]
        result = _ollama_state(spec, environment, observations)
        return CheckResult(
            result.provider_id,
            result.state,
            result.detail,
            quota_reported=result.quota_reported,
            evidence=result.evidence,
            checked_at=stamp,
            setup_hint=result.setup_hint or spec.setup_hint,
        )

    blocking = [_probe_one(environment, probe) for probe in spec.needs]
    alternatives = [_probe_one(environment, probe) for probe in spec.needs_any]
    unmet = [item for item in blocking if item.missing]
    if spec.needs_any and all(item.missing for item in alternatives):
        unmet.append(
            Observation(
                question="one of " + ", ".join(item.question for item in alternatives),
                answer="; ".join(f"{item.question} -> {item.answer}" for item in alternatives),
                missing=True,
            )
        )
    evidence = "; ".join(
        f"{item.question} -> {item.answer}" for item in blocking + alternatives
    )

    # A public Space answers an unauthenticated GET whether or not the owner has a
    # token, so ask it first: "the Space is up, your free token is missing" is a
    # different instruction to the owner than "unknown", and neither may be
    # rounded up to "available".
    probes = (
        [_remote_probe(environment, spec, probe) for probe in spec.remote]
        if (spec.remote and allow_network and environment.remote is not None)
        else []
    )
    healthy = [probe for probe in probes if probe.ok]
    remote_evidence = "; ".join(f"{p.url} -> {p.status or p.detail}" for p in probes)
    quota = next(
        (p.quota_reported for p in probes if p.quota_reported != NOT_EXPOSED),
        NOT_EXPOSED,
    )
    observed = " · ".join(part for part in (evidence, remote_evidence) if part)

    if unmet:
        missing = ", ".join(item.question for item in unmet)
        notes = " ".join(item.note for item in unmet if item.note)
        return CheckResult(
            spec.provider_id,
            TEMPORARILY_UNAVAILABLE,
            f"Not usable yet: {missing}. {spec.detail}".strip()
            + (f" Observed: {remote_evidence}." if remote_evidence else ""),
            quota_reported=quota,
            evidence=observed,
            checked_at=stamp,
            setup_hint=(spec.setup_hint + (f" {notes}" if notes else "")).strip(),
        )

    if spec.remote and not probes:
        # The remaining question can only be answered by reaching out. Until it is
        # asked, "unchecked" is the only honest answer about availability.
        return CheckResult(
            spec.provider_id,
            UNCHECKED,
            f"Local prerequisites are met ({evidence or 'none needed'}), but "
            f"{spec.remote[0]} has not been observed. Run with --remote to ask it; "
            "this platform does not claim a route works before it has seen it.",
            evidence=evidence,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )

    if spec.remote and healthy:
        first = healthy[0]
        return CheckResult(
            spec.provider_id,
            FREE_AND_AVAILABLE,
            f"{first.url} answered HTTP {first.status}"
            + (f" ({first.detail})" if first.detail else "")
            + f". {spec.detail}",
            quota_reported=quota,
            evidence=observed,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )

    if spec.remote:
        failed = probes[0]
        reason = f"HTTP {failed.status}" if failed.status else (failed.detail or "no answer")
        return CheckResult(
            spec.provider_id,
            TEMPORARILY_UNAVAILABLE,
            f"{failed.url} did not answer ({reason}). A Space that is rebuilding and a "
            "Space that has spent today's GPU allowance look identical from here, so "
            "the job stays queued instead of being retried against the clock.",
            quota_reported=quota,
            evidence=observed,
            checked_at=stamp,
            setup_hint=spec.setup_hint,
        )

    return CheckResult(
        spec.provider_id,
        FREE_AND_AVAILABLE,
        f"{spec.detail} Observed: {evidence or 'nothing external to check.'}",
        evidence=evidence,
        checked_at=stamp,
        setup_hint=spec.setup_hint,
    )


def _remote_probe(
    env: ProbeEnvironment, spec: ProviderSpec, probe: str
) -> RemoteProbe:
    kind, _, target = probe.partition(":")
    url = _space_url(spec, target) if kind == "space" else (spec.endpoint or "")
    if env.remote is None:
        return RemoteProbe(url=url, ok=False, detail="remote probing unavailable")
    try:
        return env.remote(url, capability=spec.capability)
    except policy.PolicyViolation as exc:
        return RemoteProbe(url=url, ok=False, detail=f"policy refused: {exc}")
    except Exception as exc:  # a dead or slow host is an observation, not a crash
        return RemoteProbe(url=url, ok=False, detail=f"{type(exc).__name__}: {exc}")


def check_all(
    specs: tuple[ProviderSpec, ...] | None = None,
    env: ProbeEnvironment | None = None,
    *,
    allow_network: bool = False,
) -> list[CheckResult]:
    """Every provider, one result each. A failing probe cannot abort the sweep."""
    results: list[CheckResult] = []
    for spec in specs or _all_specs():
        try:
            results.append(check_provider(spec, env, allow_network=allow_network))
        except Exception as exc:  # never let one probe hide the other sixteen
            results.append(
                CheckResult(
                    spec.provider_id,
                    UNCHECKED,
                    f"could not determine: {type(exc).__name__}: {exc}",
                    evidence="probe raised",
                )
            )
    return results


def _all_specs() -> tuple[ProviderSpec, ...]:
    from lexbrief.providers.catalogue import CATALOGUE

    return CATALOGUE


def default_remote(url: str, *, capability: str = "image", timeout: float = 8.0) -> RemoteProbe:
    """The real remote probe: one unauthenticated GET of a declared public Space.

    Goes through :func:`lexbrief.policy.guard`, so a Space that only answers on a
    metered host is refused before the socket opens. No credentials are sent: the
    token is not needed to ask whether a public Space is running.
    """
    import requests

    guarded = policy.guard(url, capability=capability, provider="hf-space-check")
    try:
        response = requests.get(guarded, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return RemoteProbe(url=url, ok=False, detail=f"{type(exc).__name__}: {exc}")
    quota = NOT_EXPOSED
    remaining = response.headers.get("x-ratelimit-remaining")
    retry_after = response.headers.get("retry-after")
    parts = []
    if remaining is not None:
        parts.append(f"x-ratelimit-remaining={remaining}")
    if retry_after is not None:
        parts.append(f"retry-after={retry_after}s")
    if parts:
        quota = ", ".join(parts) + " (headers from this response)"
    return RemoteProbe(
        url=str(response.url),
        ok=response.status_code < 400,
        status=response.status_code,
        detail=f"{response.reason}",
        quota_reported=quota,
    )
