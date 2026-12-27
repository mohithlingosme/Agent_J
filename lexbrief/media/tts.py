"""Voice-over provider abstraction with honest states and no pretend audio.

The platform can render narration only through a provider that is actually present on this machine.
Today that is the local Piper voice engine (:mod:`lexbrief.video.tools`): the binary must be on
PATH *and* at least one ``.onnx`` voice must be on disk. When neither is true the state is
``unconfigured`` — not an error, and never a silent placeholder file — and when the binary is
present but unusable (no voice, banner failure) the state is ``unavailable``.

A voice is a person's recorded speech with its own licence. Nothing here accepts a voice's licence on
the owner's behalf; the narration asset is registered with an empty licence and
``rights_reviewed=False`` so the existing media review closes it exactly like every other asset.
"""

from __future__ import annotations

import hashlib
import subprocess
from typing import Any, Callable, Mapping

from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now
from lexbrief.video import tools

STATE_READY = "ready"
STATE_UNCONFIGURED = "unconfigured"
STATE_UNAVAILABLE = "unavailable"
STATES: tuple[str, ...] = (STATE_READY, STATE_UNCONFIGURED, STATE_UNAVAILABLE)

_MAX_TEXT_CHARS = 20000

#: The documented local voice option shown on every screen that mentions narration.
LOCAL_VOICE_OPTION: dict[str, str] = {
    "provider_id": "piper",
    "label": "Piper TTS (local)",
    "state_when_missing": STATE_UNCONFIGURED,
    "engine_licence": "GPL-3.0 (engine only; grants nothing over a recorded voice)",
    "voice_location": "data/voices (override with LEXBRIEF_VOICE_DIR)",
    "voice_files": "one .onnx model and its matching .json config per voice",
    "voice_licence": "each voice carries its own licence and must be recorded on the narration asset",
    "install_policy": "owner decision only; this platform never downloads a binary or a voice model",
    "cost_inr": 0.0,
}


class TTSError(ValueError):
    """A request that cannot even be attempted (empty text, unknown voice, bad input)."""

    def __init__(self, message: str, *, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.code = code


def _provider_report(settings: Any = None, env: tools.ToolEnvironment | None = None) -> dict[str, Any]:
    report = tools.piper_report(env, settings=settings)
    state = STATE_READY
    if not report.get("path"):
        state = STATE_UNCONFIGURED
    elif not report.get("available"):
        state = STATE_UNAVAILABLE
    voices = [
        {
            "voice": str(item.get("voice") or ""),
            "path": str(item.get("path") or ""),
            "bytes": int(item.get("bytes") or 0),
            "licence": "",
            "commercial_use": "unknown",
            "rights_reviewed": False,
        }
        for item in report.get("voices") or []
    ]
    return {
        "provider_id": "piper",
        "label": "Piper TTS (local)",
        "local": True,
        "state": state,
        "installed": bool(report.get("path")),
        "path": str(report.get("path") or ""),
        "version": str(report.get("version") or ""),
        "voice_dir": str(report.get("voice_dir") or ""),
        "voices": voices,
        "voice_count": len(voices),
        "reason": str(report.get("reason") or ""),
        "setup_hint": str(report.get("setup_hint") or ""),
        "evidence": list(report.get("evidence") or []),
        "cost_inr": 0.0,
        "checked_at": str(report.get("checked_at") or utc_now()),
    }


def provider_states(
    settings: Any = None, *, env: tools.ToolEnvironment | None = None
) -> dict[str, Any]:
    """Every configured voice provider and the overall state: ready, unavailable or unconfigured.

    Only providers that already exist in this repository are listed. Paid cloud TTS providers are
    deliberately absent: policy keeps speech local and the owner has not approved a paid voice.
    """
    piper = _provider_report(settings, env)
    providers = [piper]
    if piper["state"] == STATE_READY:
        overall = STATE_READY
    elif piper["state"] == STATE_UNAVAILABLE:
        overall = STATE_UNAVAILABLE
    else:
        overall = STATE_UNCONFIGURED
    missing = []
    if overall != STATE_READY:
        missing.append(
            {
                "provider_id": piper["provider_id"],
                "state": piper["state"],
                "reason": piper["reason"],
                "setup_hint": piper["setup_hint"],
            }
        )
    return {
        "state": overall,
        "can_synthesize": overall == STATE_READY,
        "state_label": (
            "Voice-over provider ready"
            if overall == STATE_READY
            else "No voice-over provider configured"
            if overall == STATE_UNCONFIGURED
            else "Voice-over provider unavailable"
        ),
        "providers": providers,
        "missing": missing,
        "local_voice_option": dict(LOCAL_VOICE_OPTION),
        "cloud_tts": "not configured; paid speech is outside the zero-cost policy",
        "cost_inr": 0.0,
        "checked_at": piper["checked_at"],
    }


def _default_runner(argv: list[str], text: str, timeout: float) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(  # noqa: S603 - argv is a resolved local path and fixed flags
            argv,
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except FileNotFoundError:
        return (127, "", "the executable did not start")
    except subprocess.TimeoutExpired:
        return (124, "", f"no answer in {timeout:g}s")
    except OSError as exc:
        return (127, "", f"{type(exc).__name__}: {exc}")
    return (int(completed.returncode), str(completed.stdout or ""), str(completed.stderr or ""))


def refusal(
    report: Mapping[str, Any] | None = None, *, settings: Any = None
) -> dict[str, Any]:
    """The honest answer when narration was asked for and no provider can produce it."""
    current = dict(report or provider_states(settings))
    state = str(current.get("state") or STATE_UNCONFIGURED)
    first = dict((current.get("missing") or [{}])[0])
    return {
        "kind": "tts-attempt",
        "status": state,
        "created": False,
        "audio_path": "",
        "asset": None,
        "reason": first.get("reason") or "no voice-over provider is configured on this machine",
        "setup_hint": first.get("setup_hint") or LOCAL_VOICE_OPTION["voice_location"],
        "state": state,
        "cost_inr": 0.0,
        "attempted_at": utc_now(),
    }


def synthesize(
    conn: Any,
    text: str,
    *,
    voice: str = "",
    project_id: str = "",
    item_id: str = "",
    settings: Any = None,
    env: tools.ToolEnvironment | None = None,
    runner: Callable[[list[str], str, float], tuple[int, str, str]] | None = None,
    timeout: float = 300.0,
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """Render narration with the local provider, or return an honest refusal.

    Returns a dict whose ``status`` is ``ready`` with a registered ``voice_over`` asset on success,
    or ``unconfigured`` / ``unavailable`` / ``failed`` with no file and no row. Never raises for a
    missing provider; raises :class:`TTSError` only for bad input (empty text, unknown voice).
    """
    clean = str(text or "").strip()
    if not clean:
        raise TTSError("narration text is empty", code="invalid_request")
    if len(clean) > _MAX_TEXT_CHARS:
        raise TTSError(f"narration text is longer than {_MAX_TEXT_CHARS} characters", code="invalid_request")
    report = provider_states(settings, env=env)
    if report["state"] != STATE_READY:
        return refusal(report)
    provider = report["providers"][0]
    wanted = str(voice or "").strip()
    voices = list(provider.get("voices") or [])
    chosen = None
    for entry in voices:
        if wanted and wanted in (entry["voice"], entry["path"]):
            chosen = entry
            break
    if not wanted and len(voices) == 1:
        chosen = voices[0]
    if chosen is None:
        raise TTSError(
            "choose one of the voices on disk: " + (", ".join(v["voice"] for v in voices) or "none"),
            code="invalid_request",
        )

    from lexbrief.creative import library

    from lexbrief.media import assets as media_assets

    stamp = str(now or utc_now())
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    asset_id = deterministic_id("aud", "voice_over", item_id or "unassigned", project_id, chosen["voice"], digest)
    target = library.path_for_asset(item_id=item_id, asset_id=asset_id, kind="wav", settings=settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    argv = [
        provider["path"],
        "--model",
        chosen["path"],
        "--output_file",
        str(target),
    ]
    run = runner or _default_runner
    code, out, err = run(argv, clean, timeout)
    if code != 0 or not target.is_file() or target.stat().st_size == 0:
        return {
            "kind": "tts-attempt",
            "status": "failed",
            "created": False,
            "audio_path": "",
            "asset": None,
            "reason": (str(err or out).strip() or f"piper exited with code {code}")[:400],
            "setup_hint": "",
            "state": report["state"],
            "cost_inr": 0.0,
            "attempted_at": stamp,
        }
    asset = library.register_asset(
        conn,
        target,
        item_id=item_id,
        role="voice_over",
        asset_id=asset_id,
        provider="piper",
        provider_state=STATE_READY,
        prompt="",
        model=str(chosen["voice"])[:120],
        licence="",
        rights_reviewed=False,
        status=library.STATUS_READY,
        detail=media_assets.generated_provenance(
            "local",
            source=f"piper local synthesis with voice {chosen['voice']}",
            licence_basis="engine GPL-3.0; voice licence not yet recorded",
            restrictions="voice licence must be reviewed before external publication",
            permitted_uses=("narration",),
        )
        | {
            "project_id": str(project_id or ""),
            "voice": chosen["voice"],
            "text_sha256": digest,
            "text_chars": len(clean),
            "requested_by": str(actor or "owner"),
        },
        settings=settings,
        now=stamp,
    )
    return {
        "kind": "tts-attempt",
        "status": "ready",
        "created": asset.get("action") == "created",
        "audio_path": str(target),
        "asset": asset,
        "reason": "",
        "setup_hint": "",
        "state": report["state"],
        "cost_inr": 0.0,
        "attempted_at": stamp,
    }
