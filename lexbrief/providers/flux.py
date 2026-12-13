"""FLUX.1 Schnell on its public Hugging Face Space — the one remote image route.

Nothing in this module is a guess about the service it talks to. The wire shape was read
from the Space itself on 2026-12-12 (``GET /gradio_api/info`` and ``GET /config``): Gradio
5.43.1, ``api_prefix`` ``/gradio_api``, protocol ``sse_v3``, queue enabled, one named
endpoint ``/infer`` taking ``prompt, seed, randomize_seed, width, height,
num_inference_steps`` in that order, and answering with an image plus the seed it used.
:func:`read_shape` re-reads it and :func:`compare_shape` reports the difference against the
constants below, so a redesign on their side becomes a sentence in a report instead of a
mysterious failure here. The model's licence is likewise measured, not assumed: the hub
metadata for ``black-forest-labs/FLUX.1-schnell`` answered ``license: apache-2.0`` on the
same date.

The rules this adapter exists to obey:

* every request passes :func:`lexbrief.policy.guard` first, so a metered host or a
  billing-shaped path cannot be reached even by accident;
* the owner's token is read from the environment at call time and appears in no row, no log,
  no report and no returned structure — only the fact that it was present;
* the token is only ever sent to the Space's own host, including for the file download;
* a failed generation is a structured state with a reason. It never writes a placeholder,
  never rounds "no image" up to "image", and never falls back to something that costs money;
* the daily ZeroGPU allocation is a real limit. When the Space says it is spent, the answer
  recorded is *rate limited*, which the queue retries tomorrow — not a second attempt today.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from lexbrief import policy
from lexbrief.creative import library
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    FREE_QUOTA_EXHAUSTED,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
    spec_for,
)
from lexbrief.providers.registry import (
    DEFERRED,
    ERROR,
    OK,
    RATE_LIMITED,
    REFUSED,
    UNAVAILABLE,
    CallOutcome,
    ProviderDeferred,
    ProviderManual,
    ProviderRegistry,
    ProviderUnsupported,
)
from lexbrief.sysinfo import utc_now

PROVIDER_ID = "hf-flux-schnell"
#: The Space, in ``owner/name`` form — also how the ``remote`` probe in the catalogue names it.
SPACE = "black-forest-labs/FLUX.1-schnell"
MODEL = "flux.1-schnell"
MODEL_CARD = "https://huggingface.co/black-forest-labs/FLUX.1-schnell"
HUB_METADATA = "https://huggingface.co/api/models/black-forest-labs/FLUX.1-schnell"
#: Read from the Space on 2026-12-12 rather than derived: an old Gradio uses ``/api``,
#: a current one uses ``/gradio_api``, and guessing wrong looks like a dead Space.
API_PREFIX = "/gradio_api"
FN = "infer"
GRADIO_VERSION = "5.43.1"
#: What the model card's own metadata says, measured 2026-12-12.
LICENCE = "FLUX.1 Schnell — Apache-2.0 (hub metadata, read 2026-12-12)"
SHAPE_OBSERVED_ON = "2026-12-12"

#: The environment variable that holds the owner's read token. Presence is all this module
#: ever reports; the value never leaves the function that builds one request header.
TOKEN_VARIABLES = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")

#: How long to wait for one image. ZeroGPU caps a free call at about a minute of GPU time and
#: a queued Space can sit ahead of us, so this is a wall-clock ceiling, not a poll interval.
DEFAULT_TIMEOUT = 150.0


@dataclass(frozen=True)
class ApiParam:
    """One positional parameter of the Space's ``/infer`` call, as the Space declared it."""

    name: str
    label: str
    kind: str  # "string" | "number" | "boolean"
    low: float | None = None
    high: float | None = None
    default: Any = None


#: Order matters: the REST call sends a positional list, and this is the order ``/info`` gave.
PARAMS: tuple[ApiParam, ...] = (
    ApiParam("prompt", "Prompt", "string"),
    ApiParam("seed", "Seed", "number", 0.0, 2147483647.0, 0),
    ApiParam("randomize_seed", "Randomize seed", "boolean", default=True),
    ApiParam("width", "Width", "number", 256.0, 2048.0, 1024),
    ApiParam("height", "Height", "number", 256.0, 2048.0, 1024),
    ApiParam("num_inference_steps", "Number of inference steps", "number", 1.0, 50.0, 4),
)
#: The smallest distance the model accepts; it is a slider step, not an invention.
STEP = 32

#: The states this adapter can end in. ``ready`` is the only one with a file behind it.
STATE_READY = "ready"
STATE_DEFERRED = "deferred"
STATE_RATE_LIMITED = "rate_limited"
STATE_UNAVAILABLE = "unavailable"
STATE_REFUSED = "refused"
STATE_ERROR = "error"
STATES: tuple[str, ...] = (
    STATE_READY,
    STATE_DEFERRED,
    STATE_RATE_LIMITED,
    STATE_UNAVAILABLE,
    STATE_REFUSED,
    STATE_ERROR,
)

#: state → (what the call ledger says, what the asset row says, what the provider row becomes).
#: The third slot uses the registry's own state words, so a row written here can be read back by
#: :meth:`lexbrief.providers.registry.ProviderRegistry.require` without a translation table.
OUTCOME_MAP: dict[str, tuple[str, str, str]] = {
    STATE_READY: (OK, library.STATUS_READY, FREE_AND_AVAILABLE),
    STATE_DEFERRED: (DEFERRED, library.STATUS_DEFERRED, FREE_BUT_QUEUED),
    STATE_RATE_LIMITED: (RATE_LIMITED, library.STATUS_DEFERRED, FREE_QUOTA_EXHAUSTED),
    STATE_UNAVAILABLE: (UNAVAILABLE, library.STATUS_UNAVAILABLE, TEMPORARILY_UNAVAILABLE),
    STATE_REFUSED: (REFUSED, library.STATUS_UNAVAILABLE, UNSUPPORTED_OR_PAID),
    STATE_ERROR: (ERROR, library.STATUS_FAILED, TEMPORARILY_UNAVAILABLE),
}

#: Words the Space uses when the free allocation, not a bug, is the reason.
QUOTA_MARKERS = (
    "exceeded",
    "allocation",
    "gpu time",
    "zero- gpu",
    "zerogpu",
    "daily limit",
    "quota",
    "too many requests",
    "429",
)
#: Words that mean somebody is about to ask for money — the correct response is to stop.
PAYWALL_MARKERS = ("payment", "billing", "credit card", "subscribe", "pro plan", "upgrade")

Transport = Callable[..., Any]


class FluxError(RuntimeError):
    """A refusal to make the request at all, raised only by callers that asked for it."""


# --------------------------------------------------------------------------
# the token, handled so it cannot leak
# --------------------------------------------------------------------------


def token_value(environ: Mapping[str, str] | None = None) -> str:
    """The owner's token, read from the environment right now. Never stored anywhere."""
    env = environ if environ is not None else os.environ
    for name in TOKEN_VARIABLES:
        raw = str(env.get(name, "") or "").strip()
        if raw:
            return raw
    return ""


def token_present(environ: Mapping[str, str] | None = None) -> bool:
    """Whether a token exists — the only fact about it this platform reports."""
    return bool(token_value(environ))


def _auth_headers(token: str) -> dict[str, str]:
    headers = {"User-Agent": "LexBrief/1.0 (local journalism platform; owner-driven)"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _space_host() -> str:
    return (urlsplit(_base_url()).hostname or "").lower()


def _base_url() -> str:
    return str(spec_for(PROVIDER_ID).endpoint or "").rstrip("/")


# --------------------------------------------------------------------------
# one result object, so a failure carries a reason instead of a stack trace
# --------------------------------------------------------------------------


@dataclass
class FluxResult:
    """What one generation attempt ended with, in the words the panel and the ledger need."""

    state: str = STATE_ERROR
    detail: str = ""
    prompt: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    path: str = ""
    bytes: int = 0
    width: int = 0
    height: int = 0
    seed: int = 0
    asset_id: str = ""
    http_status: int = 0
    seconds: float = 0.0
    request_made: bool = False
    recorded: bool = False
    notes: list[str] = field(default_factory=list)
    error: str = ""
    cost_inr: float = 0.0
    checked_at: str = ""

    @property
    def ok(self) -> bool:
        return self.state == STATE_READY

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": PROVIDER_ID,
            "space": SPACE,
            "model": MODEL,
            "state": self.state,
            "ok": self.ok,
            "detail": self.detail,
            "error": self.error,
            "prompt": self.prompt,
            "params": dict(self.params),
            "path": self.path,
            "bytes": self.bytes,
            "width": self.width,
            "height": self.height,
            "seed": self.seed,
            "asset_id": self.asset_id,
            "http_status": self.http_status,
            "seconds": round(float(self.seconds), 2),
            "request_made": self.request_made,
            "recorded": self.recorded,
            "notes": list(self.notes),
            "licence": LICENCE,
            "cost_inr": 0.0,
            "checked_at": self.checked_at or utc_now(),
        }


def _result(state: str, detail: str, **kw: Any) -> FluxResult:
    if state not in STATES:  # a typo must not invent a sixth honest outcome
        raise ValueError(f"unknown flux state {state!r}")
    keep = {k: v for k, v in kw.items() if k in FluxResult.__dataclass_fields__}
    return FluxResult(state=state, detail=detail, **keep)


# --------------------------------------------------------------------------
# reading the Space, which is also how the owner's setup gets verified
# --------------------------------------------------------------------------


def _open(
    opener: Transport | None,
    url: str,
    *,
    capability: str = "image",
    token: str = "",
    payload: bytes | None = None,
    accept: str = "application/json",
    timeout: float = 30.0,
) -> Any:
    """Guard the URL, build the request, hand it to the transport. One place, so no path skips it."""
    guarded = policy.guard(url, capability=capability, provider=PROVIDER_ID)
    headers = _auth_headers(token)
    headers["Accept"] = accept
    body = payload
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = Request(guarded, data=body, headers=headers)
    return (opener or urlopen)(request, timeout=timeout)


def _read_json(response: Any) -> Any:
    raw = response.read() if hasattr(response, "read") else b""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    try:
        return json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}


def read_shape(
    *,
    opener: Transport | None = None,
    token: str = "",
    timeout: float = 25.0,
    with_licence: bool = True,
) -> dict[str, Any]:
    """Ask the Space what it actually accepts today, and report only what came back.

    Returns ``ok`` plus the measured Gradio version, api prefix, endpoint name and parameter
    bounds. A sleeping or unreachable Space produces ``ok: False`` with its own words — it is
    never upgraded to "works" because the constants above say it used to.
    """
    base = _base_url()
    out: dict[str, Any] = {
        "provider": PROVIDER_ID,
        "space": SPACE,
        "endpoint": base,
        "api_prefix": API_PREFIX,
        "fn": FN,
        "ok": False,
        "gradio_version": "",
        "protocol": "",
        "named_endpoints": [],
        "params": [],
        "http_status": 0,
        "detail": "",
        "licence": "",
        "cost_inr": 0.0,
        "checked_at": utc_now(),
    }
    problems: list[str] = []
    try:
        with _open(opener, f"{base}{API_PREFIX}/info", token=token, timeout=timeout) as resp:
            info = _read_json(resp)
            out["http_status"] = int(getattr(resp, "status", 200) or 200)
    except (HTTPError, URLError, policy.PolicyViolation, OSError) as exc:
        info = {}
        problems.append(f"/info: {_explain(exc)}")

    named = info.get("named_endpoints") if isinstance(info, Mapping) else None
    if isinstance(named, Mapping) and named:
        out["named_endpoints"] = sorted(str(key).lstrip("/") for key in named)
        key = f"/{FN}" if f"/{FN}" in named else sorted(named)[0]
        entry = named.get(key) or {}
        out["fn"] = str(key).lstrip("/")
        for item in entry.get("parameters") or []:
            if not isinstance(item, Mapping):
                continue
            bounds = str((item.get("type") or {}).get("description") or "")
            low, high = _bounds(bounds)
            out["params"].append(
                {
                    "name": str(item.get("parameter_name") or ""),
                    "label": str(item.get("label") or ""),
                    "kind": str((item.get("type") or {}).get("type") or ""),
                    "low": low,
                    "high": high,
                    "default": item.get("parameter_default"),
                    "component": str(item.get("component") or ""),
                }
            )

    try:
        with _open(opener, f"{base}/config", token=token, timeout=timeout) as resp:
            cfg = _read_json(resp)
    except (HTTPError, URLError, policy.PolicyViolation, OSError) as exc:
        cfg = {}
        problems.append(f"/config: {_explain(exc)}")
    if isinstance(cfg, Mapping) and cfg.get("components"):
        out["gradio_version"] = str(cfg.get("version") or "")
        out["protocol"] = str(cfg.get("protocol") or "")
        out["api_prefix"] = str(cfg.get("api_prefix") or API_PREFIX)
        by_id = {c.get("id"): c for c in cfg.get("components") or [] if isinstance(c, Mapping)}
        for dep in cfg.get("dependencies") or []:
            if not isinstance(dep, Mapping) or dep.get("api_name") != FN:
                continue
            sliders = []
            for cid in dep.get("inputs") or []:
                comp = by_id.get(cid) or {}
                props = comp.get("props") or {}
                if comp.get("type") == "slider":
                    sliders.append(
                        {
                            "label": str(props.get("label") or ""),
                            "low": props.get("minimum"),
                            "high": props.get("maximum"),
                            "step": props.get("step"),
                            "default": props.get("value"),
                        }
                    )
            out["slider_ranges"] = sliders
            out["queue"] = bool(dep.get("queue"))
            out["outputs"] = len(dep.get("outputs") or [])
            break

    if with_licence:
        try:
            with _open(opener, HUB_METADATA, token="", timeout=timeout) as resp:
                hub = _read_json(resp)
            card = hub.get("cardData") or {} if isinstance(hub, Mapping) else {}
            declared = str(card.get("license") or "").strip()
            if declared:
                out["licence"] = declared
                out["pipeline"] = str(hub.get("pipeline_tag") or "")
        except (HTTPError, URLError, policy.PolicyViolation, OSError) as exc:
            problems.append(f"hub metadata: {_explain(exc)}")

    out["ok"] = bool(out["params"]) and bool(out["gradio_version"])
    if out["ok"]:
        out["detail"] = (
            f"Gradio {out['gradio_version']} on {out['endpoint']}, endpoint /{out['fn']} "
            f"with {len(out['params'])} parameters; protocol {out['protocol'] or 'unknown'}."
        )
    else:
        out["detail"] = "The Space did not describe its API to us. " + " ".join(
            p for p in problems if p
        )[:400]
    out["problems"] = problems
    return out


def _bounds(description: str) -> tuple[float | None, float | None]:
    """Pull ``between 256 and 2048`` out of Gradio's own parameter description."""
    words = str(description or "").replace(",", " ").split()
    try:
        at = words.index("between")
    except ValueError:
        return None, None
    try:
        return float(words[at + 1]), float(words[at + 3])
    except (IndexError, ValueError):
        return None, None


def _explain(exc: BaseException) -> str:
    if isinstance(exc, HTTPError):
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # the body is a courtesy, not a requirement
            body = ""
        return f"HTTP {exc.code} {body}".strip()
    if isinstance(exc, policy.PolicyViolation):
        return f"refused by policy: {exc}"
    if isinstance(exc, URLError):
        return f"network: {exc.reason}"
    return f"{type(exc).__name__}: {exc}"


def compare_shape(shape: Mapping[str, Any]) -> list[str]:
    """Differences between what the Space says today and what this code was written against.

    Drift is reported, not auto-healed: silently sending a new parameter order would turn a
    reviewed adapter into an unreviewed one.
    """
    notes: list[str] = []
    if not shape or not shape.get("params"):
        return ["the Space's parameter list could not be read, so no comparison is possible"]
    seen = [str(item.get("name")) for item in shape.get("params") or []]
    wanted = [param.name for param in PARAMS]
    if seen != wanted:
        notes.append(f"parameters are {seen}, code sends {wanted}")
    declared = str(shape.get("api_prefix") or "")
    if declared and declared != API_PREFIX:
        notes.append(f"api prefix is {declared}, code uses {API_PREFIX}")
    version = str(shape.get("gradio_version") or "")
    if version and version != GRADIO_VERSION:
        notes.append(f"Gradio is {version}, this adapter was written against {GRADIO_VERSION}")
    for item in shape.get("params") or []:
        match = next((p for p in PARAMS if p.name == item.get("name")), None)
        if match is None:
            notes.append(f"{item.get('name')} is new on the Space and unknown to this adapter")
            continue
        for key, code_value in (("low", match.low), ("high", match.high)):
            got = item.get(key)
            if got is None or code_value is None:
                continue
            if float(got) != float(code_value):
                notes.append(f"{match.name} {key} is {got:g}, code expects {code_value:g}")
    return notes


# --------------------------------------------------------------------------
# the call
# --------------------------------------------------------------------------


def _clean_prompt(value: object) -> str:
    return " ".join(str(value or "").split())[:1200]


def _resolved(
    *,
    seed: int | None,
    width: int,
    height: int,
    steps: int,
    randomize: bool,
) -> tuple[dict[str, Any], list[str]]:
    """The payload for ``/infer``, checked against the bounds the Space published.

    Anything out of range is a caller bug or a bad template size, and it is said here rather
    than sent to a free GPU and failed there.
    """
    problems: list[str] = []
    values = {
        "prompt": "",
        "seed": 0 if seed is None else int(seed),
        "randomize_seed": bool(randomize),
        "width": int(width),
        "height": int(height),
        "num_inference_steps": int(steps),
    }
    for param in PARAMS:
        if param.kind != "number":
            continue
        got = float(values[param.name])
        if param.low is not None and got < float(param.low):
            problems.append(f"{param.name}={values[param.name]:g} is below {param.low:g}")
        if param.high is not None and got > float(param.high):
            problems.append(f"{param.name}={values[param.name]:g} is above {param.high:g}")
    for name in ("width", "height"):
        if values[name] % STEP:
            problems.append(f"{name}={values[name]} is not a multiple of {STEP}")
    return values, problems


def _payload(values: Mapping[str, Any]) -> list[Any]:
    return [values[param.name] for param in PARAMS]


def _iter_sse(lines: Iterable[bytes]) -> Iterable[tuple[str, str]]:
    """Yield ``(event, data)`` pairs from an SSE byte stream, in order."""
    event = ""
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n") if isinstance(raw, bytes) else str(raw)
        line = line.strip()
        if line.startswith("event:"):
            event = line[6:].strip() or "message"
            continue
        if line.startswith("data:"):
            data.append(line[5:].strip())
            continue
        if line == "" and (event or data):
            yield event or "message", "\n".join(data)
            event, data = "", []
    if event or data:
        yield event or "message", "\n".join(data)


def _image_ref(value: Any) -> tuple[str, int]:
    """Return ``(url_or_data_url, seed)`` from one Gradio output list.

    Gradio 5 hands an Image component as ``{"image": {"url": …}}``; a FileData-style dict and a
    bare string both appear in the wild, so all three are accepted and none is assumed.
    """
    items = value if isinstance(value, (list, tuple)) else [value]
    seed = 0
    ref = ""
    for index, item in enumerate(items):
        if isinstance(item, Mapping):
            inner = item.get("image") if isinstance(item.get("image"), Mapping) else item
            url = str(inner.get("url") or "").strip() if isinstance(inner, Mapping) else ""
            if not url and isinstance(inner, Mapping):
                url = str(inner.get("path") or "").strip()
            if url:
                ref = ref or url
            elif isinstance(item, Mapping) and str(item.get("data", "")).startswith("data:image/"):
                ref = ref or str(item["data"])
        elif isinstance(item, str) and item.startswith("data:image/"):
            ref = ref or item
        elif index and isinstance(item, (int, float)) and not isinstance(item, bool):
            seed = int(item)
    return ref, seed


def _same_host(url: str) -> bool:
    host = (urlsplit(str(url)).hostname or "").lower()
    return host == _space_host() or host.endswith(".hf.space")


def _fetch_bytes(opener: Transport | None, url: str, *, token: str, timeout: float) -> tuple[bytes, int]:
    """Download the finished file, from the Space's host only, with the token only there."""
    absolute = url if url.startswith("http") else urljoin(_base_url() + "/", url.lstrip("/"))
    if not _same_host(absolute):
        raise FluxError(
            f"the Space pointed at {(urlsplit(absolute).hostname or absolute)},"
            " which is not the Space's own host. Nothing was fetched and no token was sent."
        )
    with _open(
        opener, absolute, token=token, accept="image/*,*/*", timeout=max(10.0, timeout / 3)
    ) as resp:
        data = resp.read() if hasattr(resp, "read") else b""
        status = int(getattr(resp, "status", 200) or 200)
    return bytes(data or b""), status


def _decode_data_url(url: str) -> bytes:
    import base64

    _, _, payload = url.partition(",")
    return base64.b64decode(payload, validate=False)


def generate(
    prompt: object,
    *,
    conn: Any = None,
    item_id: str = "",
    role: str = "featured",
    settings: Any = None,
    width: int = 1024,
    height: int = 1024,
    steps: int = 4,
    seed: int | None = None,
    randomize: bool = True,
    environ: Mapping[str, str] | None = None,
    allow_anonymous: bool = False,
    require_registry: bool = True,
    save_dir: object = "",
    select: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
    opener: Transport | None = None,
    now: str = "",
) -> FluxResult:
    """Ask the Space for one image and file it honestly.

    With ``conn`` and ``item_id`` the result lands in the media library under ``role``, tagged
    with the prompt, the model and the licence, and ``rights_reviewed`` left false because that
    is the owner's call. Without them it is written to ``save_dir`` (or the item's ``incoming``
    directory) and nothing is claimed. ``select`` is deliberately false by default: a generated
    picture becomes the asset a pack uses only when someone says so.

    Every branch returns a :class:`FluxResult`; none of them fabricate a file. ``opener`` is the
    one seam tests use, and it is still guarded by policy on the way through.
    """
    started = time.monotonic()
    clean = _clean_prompt(prompt)
    values, problems = _resolved(
        seed=seed, width=width, height=height, steps=steps, randomize=randomize
    )
    values["prompt"] = clean
    stamp = now or utc_now()
    common: dict[str, Any] = {"prompt": clean, "params": dict(values), "checked_at": stamp}

    def finish(result: FluxResult, *, record: bool = False) -> FluxResult:
        result.seconds = time.monotonic() - started
        result.checked_at = stamp
        if record and conn is not None:
            call_status, _, _ = OUTCOME_MAP.get(result.state, (ERROR, "", ""))
            ProviderRegistry(conn).record_call(
                CallOutcome(
                    PROVIDER_ID,
                    call_status,
                    seconds=result.seconds,
                    detail=result.detail or result.error,
                    item_id=item_id,
                    capability="image",
                    quota_reported=str(spec_for(PROVIDER_ID).quota_documented),
                )
            )
            result.recorded = True
        return result

    def file_the_failure(state: str, detail: str, *, error: str = "", **kw: Any) -> FluxResult:
        """Record an attempt that produced nothing. §28: a failure is written down, not hidden."""
        result = _result(state, detail, error=error, **common, **kw)
        if conn is not None and item_id:
            _, asset_status, provider_state = OUTCOME_MAP.get(state, (ERROR, library.STATUS_FAILED, ""))
            target = Path(save_dir or library.incoming_directory(item_id, settings)) / _suggested_name(
                clean, role
            )
            try:
                row = library.register_asset(
                    conn,
                    target,
                    item_id=item_id,
                    role=role,
                    provider=PROVIDER_ID,
                    provider_state=provider_state,
                    prompt=clean,
                    model=MODEL,
                    licence=LICENCE,
                    licence_url=MODEL_CARD,
                    rights_reviewed=False,
                    status=asset_status,
                    error=_short(error or detail),
                    detail={"attempt": state, "seconds": round(result.seconds, 2)},
                    allow_missing=True,
                    settings=settings,
                    now=stamp,
                )
                result.asset_id = str(row.get("asset_id") or "")
                result.path = str(row.get("path") or "")
            except library.LibraryError as exc:
                result.notes.append(f"the failure could not be filed: {exc}")
        return finish(result, record=result.request_made)

    # -- preflight: policy, then the registry, then the arithmetic -------------
    if not policy.automatic_generation_allowed(PROVIDER_ID):
        return finish(_result(STATE_REFUSED, f"{PROVIDER_ID} is manual-only under the zero-cost policy.", **common))
    if not clean:
        return finish(_result(STATE_ERROR, "no prompt was given, so nothing was asked for.", **common))
    if require_registry and conn is not None:
        try:
            ProviderRegistry(conn).require(PROVIDER_ID)
        except ProviderManual as exc:
            return file_the_failure(STATE_UNAVAILABLE, str(exc), error=exc.__class__.__name__)
        except ProviderDeferred as exc:
            # "Queued, ask again later" and "the owner has to set something up first" are not the
            # same instruction, and the row the library keeps should say which one happened.
            state = (
                STATE_DEFERRED
                if str(getattr(exc, "state", "")) in (FREE_BUT_QUEUED, UNCHECKED, FREE_QUOTA_EXHAUSTED)
                else STATE_UNAVAILABLE
            )
            return file_the_failure(state, str(exc), error=exc.__class__.__name__)
        except ProviderUnsupported as exc:
            return file_the_failure(STATE_REFUSED, str(exc), error=exc.__class__.__name__)
    if problems:
        return finish(
            _result(
                STATE_ERROR,
                "refused before the request: " + "; ".join(problems)
                + f". The Space accepts {width_hint()}.",
                **common,
            )
        )

    token = token_value(environ)
    if not token and not allow_anonymous:
        return file_the_failure(
            STATE_UNAVAILABLE,
            f"No Hugging Face token is set, so the Space would be asked anonymously and "
            f"ZeroGPU caps anonymous calls at two minutes. {spec_for(PROVIDER_ID).setup_hint}",
            error="token_missing",
        )

    base = _base_url()
    call_url = f"{base}{API_PREFIX}/call/{FN}"
    body = json.dumps({"data": _payload(values)}, ensure_ascii=False).encode("utf-8")
    deadline = started + max(20.0, float(timeout))

    # -- the call itself ------------------------------------------------------
    try:
        opener_fn = opener or urlopen
        with _open(
            opener_fn,
            call_url,
            token=token,
            payload=body,
            accept="application/json",
            timeout=min(30.0, deadline - time.monotonic()),
        ) as resp:
            posted = _read_json(resp)
            request_status = int(getattr(resp, "status", 200) or 200)
    except policy.PolicyViolation as exc:
        return file_the_failure(STATE_REFUSED, f"{exc}", error="policy_violation")
    except HTTPError as exc:
        text = _explain(exc)
        state = STATE_RATE_LIMITED if _quota_shaped(text) else STATE_UNAVAILABLE
        if _paywall_shaped(text):
            state = STATE_REFUSED
        return file_the_failure(
            state,
            f"the Space refused the request ({text}). Nothing was generated and no paid route "
            "was tried instead.",
            error=f"http_{exc.code}",
            http_status=exc.code,
            request_made=True,
        )
    except (URLError, OSError) as exc:
        return file_the_failure(
            STATE_UNAVAILABLE,
            f"the Space could not be reached: {_explain(exc)}. It may be sleeping; that is a "
            "wait, not a failure to retry on another service.",
            error="network",
            request_made=True,
        )

    event_id = str((posted or {}).get("event_id") or "").strip() if isinstance(posted, Mapping) else ""
    if not event_id:
        return file_the_failure(
            STATE_ERROR,
            f"the Space answered HTTP {request_status} without an event id, so there was "
            f"nothing to follow: {_short(_dump(posted))}",
            error="no_event_id",
            http_status=request_status,
            request_made=True,
        )

    stream_url = f"{call_url}/{event_id}"
    value: Any = None
    seed_used = 0
    ref = ""
    last_error = ""
    status_seen = request_status
    try:
        with _open(
            opener_fn,
            stream_url,
            token=token,
            accept="text/event-stream",
            timeout=min(60.0, max(10.0, deadline - time.monotonic())),
        ) as resp:
            status_seen = int(getattr(resp, "status", 200) or 200)
            for event, data in _iter_sse(resp):
                if time.monotonic() > deadline:
                    return file_the_failure(
                        STATE_DEFERRED,
                        f"the Space was still working after {timeout:.0f}s, so the wait was "
                        "abandoned rather than blocked on. Nothing was written.",
                        error="timeout",
                        http_status=status_seen,
                        request_made=True,
                    )
                if event == "error":
                    payload = _json_or_text(data)
                    last_error = _short(str(payload.get("error") or payload.get("message") or data))
                    continue
                if event in ("data", "complete"):
                    payload = _json_or_text(data)
                    if isinstance(payload, Mapping) and "value" in payload:
                        value = payload.get("value")
                        ref, got_seed = _image_ref(value)
                        seed_used = got_seed or seed_used
                if event == "complete":
                    break
    except policy.PolicyViolation as exc:
        return file_the_failure(STATE_REFUSED, f"{exc}", error="policy_violation", request_made=True)
    except HTTPError as exc:
        text = _explain(exc)
        state = STATE_RATE_LIMITED if _quota_shaped(text) else STATE_UNAVAILABLE
        if _paywall_shaped(text):
            state = STATE_REFUSED
        # Python 3.11 cannot hold a multi-line expression inside an f-string, and the sentence
        # differs by state anyway, so it is assembled before the call.
        tail = (
            "The free GPU allocation is spent for today; the queue can ask again tomorrow."
            if state == STATE_RATE_LIMITED
            else "This is the Space's problem today, not a reason to try a paid route."
        )
        return file_the_failure(
            state,
            f"the result stream failed ({text}). {tail}",
            error=f"http_{exc.code}",
            http_status=exc.code,
            request_made=True,
        )
    except (URLError, OSError) as exc:
        return file_the_failure(
            STATE_UNAVAILABLE,
            f"the result stream stopped: {_explain(exc)}. No partial image was saved.",
            error="network",
            request_made=True,
        )

    if last_error and not ref:
        state = STATE_RATE_LIMITED if _quota_shaped(last_error) else STATE_ERROR
        if _paywall_shaped(last_error):
            state = STATE_REFUSED
        return file_the_failure(
            state,
            f"the Space reported a problem instead of an image: {last_error}",
            error=_short(last_error, 120),
            http_status=status_seen,
            request_made=True,
            seed=seed_used,
        )
    if not ref:
        return file_the_failure(
            STATE_ERROR,
            "the Space finished without an image in the answer, which is its problem, not a "
            "reason to write a placeholder.",
            error="no_image_in_answer",
            http_status=status_seen,
            request_made=True,
            seed=seed_used,
            notes=[f"payload keys: {_short(_dump(value), 160)}"],
        )

    fetch_status = 0
    try:
        if ref.startswith("data:"):
            raw = _decode_data_url(ref)
        else:
            raw, fetch_status = _fetch_bytes(opener_fn, ref, token=token, timeout=timeout)
    except FluxError as exc:
        return file_the_failure(
            STATE_REFUSED, str(exc), error="foreign_host", http_status=status_seen, request_made=True
        )
    except HTTPError as exc:
        return file_the_failure(
            STATE_UNAVAILABLE,
            f"the image finished but the file itself was refused ({_explain(exc)}).",
            error=f"http_{exc.code}",
            http_status=exc.code,
            request_made=True,
        )
    except (URLError, OSError, ValueError) as exc:
        return file_the_failure(
            STATE_UNAVAILABLE,
            f"the image finished but could not be downloaded: {_explain(exc)}",
            error="download_failed",
            http_status=status_seen,
            request_made=True,
        )

    if not raw:
        return file_the_failure(
            STATE_ERROR,
            "the Space returned an empty body where the image should be. That is recorded as a "
            "failure; an empty file is never called an image.",
            error="empty_body",
            http_status=fetch_status or status_seen,
            request_made=True,
        )

    target = _destination(
        clean=clean, role=role, item_id=item_id, conn=conn, settings=settings, save_dir=save_dir
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    working = target.with_name(target.name + ".part")
    working.write_bytes(raw)
    facts = library.measure(working)
    if not facts.get("exists") or str(facts.get("kind") or "") not in ("png", "jpg", "webp", "gif"):
        working.unlink(missing_ok=True)
        return file_the_failure(
            STATE_ERROR,
            f"what came back is not a readable image (header says "
            f"{facts.get('detail') or 'unknown'}). It was discarded rather than filed.",
            error="not_an_image",
            request_made=True,
        )
    if facts.get("width") != int(values["width"]) or facts.get("height") != int(values["height"]):
        # Not fatal — the model sometimes rounds to its latent grid — but it is said out loud,
        # because a card sized for 1024 wide receiving 768 is something the owner should know.
        common.setdefault("notes", []).append(
            f"asked for {values['width']}x{values['height']}, got "
            f"{facts.get('width')}x{facts.get('height')}"
        )
    working.replace(target)

    result = _result(
        STATE_READY,
        f"One {facts.get('kind')} image from {SPACE} at "
        f"{facts.get('width')}x{facts.get('height')}, {(facts.get('bytes') or 0) // 1024} KB, "
        f"seed {seed_used or values['seed']}, ₹0.",
        **common,
    )
    result.path = str(target)
    result.bytes = int(facts.get("bytes") or 0)
    result.width = int(facts.get("width") or 0)
    result.height = int(facts.get("height") or 0)
    result.seed = int(seed_used or values["seed"])
    result.http_status = fetch_status or status_seen
    result.notes = list(common.get("notes") or [])

    if conn is not None and item_id:
        row = library.register_asset(
            conn,
            target,
            item_id=item_id,
            role=role,
            provider=PROVIDER_ID,
            provider_state=FREE_AND_AVAILABLE,
            prompt=clean,
            model=MODEL,
            licence=LICENCE,
            licence_url=MODEL_CARD,
            rights_reviewed=False,
            status=library.STATUS_READY,
            detail={
                "space": SPACE,
                "event_id": event_id,
                "gradio": GRADIO_VERSION,
                "seconds": round(time.monotonic() - started, 2),
                "anonymous": not token,
                "requested": f"{values['width']}x{values['height']}",
            },
            settings=settings,
            now=stamp,
        )
        result.asset_id = str(row.get("asset_id") or "")
        if select:
            try:
                library.select_asset(
                    conn,
                    result.asset_id,
                    now=stamp,
                    reason="generated on the owner's request by the FLUX.1 Schnell adapter",
                )
            except library.LibraryError as exc:
                result.notes.append(f"generated, but not selected: {exc}")
    return finish(result, record=True)


def width_hint() -> str:
    """The size rule, in the words a template author needs."""
    return f"{STEP}-pixel multiples between 256 and 2048"


def quota_text() -> str:
    """The documented free-tier ceiling, quoted from the catalogue so it is stated once."""
    return str(spec_for(PROVIDER_ID).quota_documented)


def _suggested_name(prompt: str, role: str) -> str:
    slug = "-".join(word for word in (prompt or "untitled").lower().split()[:4] if word.isalnum())
    return f"flux-{role}-{slug or 'image'}.png"


def _destination(
    *,
    clean: str,
    role: str,
    item_id: str,
    conn: Any,
    settings: Any,
    save_dir: object,
) -> Path:
    """Where the bytes go: the library's addressed path when it can be, an honest fallback when not."""
    name = _suggested_name(clean, role)
    if str(save_dir or "").strip():
        return Path(str(save_dir).strip()) / name
    if conn is not None and item_id:
        asset_id = library.asset_id_for(item_id=item_id, role=role, path=name)
        return library.path_for_asset(item_id=item_id, asset_id=asset_id, kind="png", settings=settings)
    return Path("data") / "media" / (item_id or "unassigned") / name


def _json_or_text(data: str) -> Any:
    try:
        return json.loads(data or "{}")
    except ValueError:
        return {"error": data}


def _dump(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def _short(value: object, limit: int = 400) -> str:
    return " ".join(str(value or "").split())[:limit]


def _quota_shaped(text: object) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in QUOTA_MARKERS)


def _paywall_shaped(text: object) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in PAYWALL_MARKERS) or policy.billing_shaped(
        str(text or "")
    )


def render_report(result: FluxResult) -> str:
    """The plain-text answer for ``scripts\\creative.cmd flux``. Truthful, and short."""
    data = result.as_dict()
    lines = [
        f"FLUX.1 Schnell — {data['state']}",
        f"  prompt    : {data['prompt'][:90] or '(none)'}",
        f"  asked     : {data['params'].get('width')}x{data['params'].get('height')} "
        f"at {data['params'].get('num_inference_steps')} steps, seed "
        f"{data['params'].get('seed')}, randomize "
        f"{data['params'].get('randomize_seed')}",
        f"  answer    : {data['detail'] or data['error'] or 'nothing recorded'}",
    ]
    if data["path"]:
        if data["ok"]:
            lines.append(
                f"  file      : {data['path']} ({data['width']}x{data['height']}, "
                f"{data['bytes']} bytes)"
            )
        else:
            lines.append(
                f"  filed at  : {data['path']} — no file there, and none claimed; this is where"
                " the attempt is recorded"
            )
    if data["asset_id"]:
        if data["ok"]:
            lines.append(f"  asset     : {data['asset_id']} (rights review outstanding)")
        else:
            # A failure row is a record of an attempt, not a picture waiting for a rights check —
            # saying "rights review outstanding" here would imply there is something to review.
            lines.append(
                f"  asset     : {data['asset_id']} — filed as {data['state']},"
                " so there is nothing to review yet"
            )
    for note in data["notes"]:
        lines.append(f"  note      : {note}")
    lines += [
        f"  reached   : {'yes' if data['request_made'] else 'no request was made'}"
        f" · HTTP {data['http_status'] or '—'} · {data['seconds']}s",
        f"  ledger    : {'call recorded' if data['recorded'] else 'no call recorded'}",
        f"  licence   : {LICENCE}",
        "  cost      : ₹0.00",
    ]
    return "\n".join(lines)


def _plain(value: object) -> str:
    """A bound the way the Space wrote it: 2147483647, not 2.14748e+09."""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def render_shape_report(shape: Mapping[str, Any]) -> str:
    """What the Space said about itself, plus whether it still matches this adapter."""
    lines = [
        f"Space      : {shape.get('space')}",
        f"Endpoint   : {shape.get('endpoint')}",
        f"Answering  : {'yes' if shape.get('ok') else 'no'} · HTTP {shape.get('http_status') or '—'}",
        f"Gradio     : {shape.get('gradio_version') or 'unknown'}"
        f" · prefix {shape.get('api_prefix') or 'unknown'}"
        f" · protocol {shape.get('protocol') or 'unknown'}",
        f"Named API  : {', '.join(shape.get('named_endpoints') or []) or 'none read'}",
        f"Hub licence: {shape.get('licence') or 'not read'}",
        f"Read at    : {shape.get('checked_at')}",
        "",
        "Parameters as the Space declares them:",
    ]
    for item in shape.get("params") or []:
        bounds = (
            f"{_plain(item.get('low'))}–{_plain(item.get('high'))}"
            if item.get("low") is not None and item.get("high") is not None
            else "not numeric"
            if item.get("kind") != "number"
            else "free text"
        )
        lines.append(
            f"  {item.get('name'):<20} {str(item.get('kind')):<8} {str(item.get('label')):<24}"
            f" {bounds:<18} default {item.get('default')}"
        )
    if not shape.get("params"):
        lines.append(f"  (nothing read — {shape.get('detail')})")
    drift = compare_shape(shape)
    lines.append("")
    lines.append("Against this adapter:")
    lines.extend(f"  {note}" for note in (drift or ["identical: parameters, bounds and prefix match"]))
    lines.append("")
    lines.append(f"Detail: {shape.get('detail')}")
    lines.append("Cost: ₹0.00 — this is a read of a public Space's own description.")
    return "\n".join(lines)
