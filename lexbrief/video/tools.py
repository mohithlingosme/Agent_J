"""What this machine can build a video with — measured, and never installed.

Three tools stand between a storyboard and an MP4: **FFmpeg** assembles, **Piper** speaks the
narration, **whisper.cpp** can transcribe what was actually said. None of them is in the venv, and
this platform does not put them there: §28 forbids an integration that pretends, and downloading a
binary or a model file is the owner's decision on a metered laptop with 8 GB of RAM. So every
function here answers one narrow question — is the executable on PATH, what does *its own* banner
say, which encoders does *its own* list contain — and reports the observation, including the answer
"not found".

Three rules hold this module together:

* **Nothing is claimed from a documentation page.** An encoder exists here if ``ffmpeg -encoders``
  printed it on this machine, at this moment. A voice exists if its ``.onnx`` file is on disk. A
  Whisper model exists if the ``.bin`` is on disk, and its size is measured from the file rather
  than quoted from a README.
* **A capability that is missing is a state, not an error.** :func:`capabilities` returns
  ``routes: {...: False}`` plus the exact setup sentence the owner has to carry out, so the studio
  can plan a render that will not happen and say why. Callers raise nothing over a missing binary.
* **Rights are not this module's to decide.** Piper's engine is GPL-3.0 and grants nothing over a
  voice; each voice carries its own licence. So a voice found on disk is reported as found, with its
  licence left blank and unreviewed, and the review happens where every other asset's review happens
  — :func:`lexbrief.creative.library.mark_reviewed`.

:func:`encode_check` is the one function that goes further than reading a banner: it asks FFmpeg to
encode a tenth of a second of black to a temporary file and looks at the result, because a build can
*list* ``h264_qsv`` and still fail on a machine whose graphics driver will not open the Media SDK.
That is opt-in for exactly that reason — it starts a process and writes a file — and it is the only
way this platform can say Quick Sync works here instead of hoping.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from lexbrief.sysinfo import utc_now


class ToolError(Exception):
    """A question that could not be asked — as distinct from a tool that is not there."""


#: Encoders this platform would use, and nothing else is looked for. A name absent from the tool's own
#: output is reported as absent, whatever the documentation says it should contain.
ENCODERS_OF_INTEREST: tuple[str, ...] = (
    "h264_qsv",
    "hevc_qsv",
    "libx264",
    "libx265",
    "aac",
    "libvpx-vp9",
)

#: The ones that offload work to the integrated GPU rather than to the two CPU cores.
HARDWARE_ENCODERS: tuple[str, ...] = ("h264_qsv", "hevc_qsv")

#: Provider ids in :mod:`lexbrief.providers.catalogue` that these tools stand behind. Read so the
#: panel can show the declared licence and quota next to the measurement.
PROVIDER_IDS: tuple[str, ...] = ("ffmpeg", "piper", "whisper-cpp", "hf-ltx-2-3")

_PROBE_TIMEOUT_SECONDS = 25.0


def run_command(argv: list[str], *, timeout: float = _PROBE_TIMEOUT_SECONDS) -> tuple[int, str, str]:
    """Ask a local binary a question and hand back (exit code, stdout, stderr).

    The exit code is a number even when the process could not be started: ``127`` for a binary that
    is on PATH but will not launch, ``124`` for one that hung past the timeout. Both are observations
    — a broken install is a fact worth reporting, not an exception that hides the other two tools.
    """
    try:
        completed = subprocess.run(  # noqa: S603 - argv is built from a resolved local path
            argv,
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
    return (
        int(completed.returncode),
        str(completed.stdout or ""),
        str(completed.stderr or ""),
    )


@dataclass
class ToolEnvironment:
    """Everything a tool probe is allowed to look at. Replace any field in a test.

    A test that depends on whether the developer's laptop has FFmpeg is not a test, so nothing in this
    module reaches for ``shutil.which`` or ``subprocess`` directly — it asks the environment, whose
    defaults are the real ones.
    """

    which: Callable[[str], str | None] = shutil.which
    run: Callable[[list[str]], tuple[int, str, str]] = run_command
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    clock: Callable[[], str] = utc_now
    temp_root: Callable[[], str] = tempfile.gettempdir

    @classmethod
    def for_settings(cls, settings: Any = None) -> "ToolEnvironment":
        """The real environment. ``settings`` is accepted for symmetry and for a future floor."""
        return cls()


def _text(value: object, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


# --------------------------------------------------------------------------
# ffmpeg
# --------------------------------------------------------------------------


#: A line from ``ffmpeg -encoders``: the column indent, the six-character flags field (dots are the
#: capabilities a build does *not* have), then the encoder name. Requiring the indent and the flags is
#: what keeps a sentence in a changelog from being read as a codec.
_ENCODER_LINE = re.compile(r"^ {1,3}([VASHBDF.]{6}) +([a-z0-9_.+-]+)(?: +|$)", re.M | re.I)


def parse_encoders(output: str) -> list[str]:
    """The encoders of interest that this build's own ``-encoders`` output named.

    Deliberately a whitelist rather than everything on the page: :data:`ENCODERS_OF_INTEREST` is what
    :mod:`lexbrief.video.assembly` can actually choose, so a long list of obscure codecs would be
    decoration. Order follows the whitelist, so the report reads the same on two different builds.
    """
    seen = {
        str(match.group(2)).strip().lower() for match in _ENCODER_LINE.finditer(str(output or ""))
    }
    return [name for name in ENCODERS_OF_INTEREST if name in seen]


def parse_version(output: str) -> str:
    """The version string from the tool's own banner, first line, not from a package index.

    A line counts only when it carries the word "version" *and* a digit, because the failure this is
    guarding against is a loader printing "no version information available (required by ...)" — prose
    that names the word and tells nothing about the build.
    """
    for line in str(output or "").splitlines():
        if "version" in line.lower() and any(char.isdigit() for char in line):
            return _text(line, 160)
    return ""


def ffmpeg_report(env: ToolEnvironment | None = None, *, settings: Any = None) -> dict[str, Any]:
    """Is FFmpeg here, what version does it say it is, and which encoders does it actually list?

    Returns ``available: False`` with a reason and an owner-facing ``setup_hint`` when the binary is
    not on PATH. Nothing here installs it: the catalogue's note stands — a static Windows build comes
    from gyantech.dev or BtbN's builds, and neither source is verified as authoritative by this
    platform, so the choice stays the owner's.
    """
    environment = env or ToolEnvironment.for_settings(settings)
    path = environment.which("ffmpeg")
    report: dict[str, Any] = {
        "tool": "ffmpeg",
        "provider_id": "ffmpeg",
        "path": str(path) if path else "",
        "version": "",
        "encoders": [],
        "hardware_encoder": "",
        "software_encoder": "",
        "encoder": "",
        "ffprobe": "",
        "available": False,
        "reason": "",
        "evidence": [],
        "setup_hint": "",
        "cost_inr": 0.0,
        "checked_at": environment.clock(),
    }
    if not path:
        report["reason"] = "ffmpeg is not on PATH on this machine"
        report["setup_hint"] = (
            "Approve and install a static FFmpeg build, then put its directory on PATH. This platform"
            " never downloads a binary for you, and no render is attempted until it finds one."
        )
        report["evidence"] = ["which ffmpeg -> not found"]
        return report

    code, out, err = environment.run([str(path), "-hide_banner", "-version"])
    report["evidence"].append(f"ffmpeg -hide_banner -version -> exit {code}")
    report["version"] = parse_version(out or err)
    if code != 0 and not report["version"]:
        report["reason"] = (
            f"ffmpeg is on PATH at {path} but its version banner did not print (exit {code}):"
            f" {_text(err or out, 160)}"
        )
        report["setup_hint"] = "Reinstall or repair FFmpeg; a binary that will not answer is not a route."
        return report

    code, out, err = environment.run([str(path), "-hide_banner", "-encoders"])
    report["evidence"].append(f"ffmpeg -hide_banner -encoders -> exit {code}")
    if code != 0:
        out = ""
    report["encoders"] = parse_encoders(out)
    report["hardware_encoder"] = next((e for e in HARDWARE_ENCODERS if e in report["encoders"]), "")
    report["software_encoder"] = "libx264" if "libx264" in report["encoders"] else ""
    # The choice the assembly step gets, stated once here so a report and a command never disagree.
    report["encoder"] = report["hardware_encoder"] or report["software_encoder"]
    probe = environment.which("ffprobe")
    report["ffprobe"] = str(probe) if probe else ""
    if not report["encoders"]:
        report["reason"] = (
            "ffmpeg answered but listed none of the encoders this platform uses, so nothing can be"
            " assembled with it"
        )
        report["setup_hint"] = (
            "A build without libx264 is usually a stripped or GPL-minimal one. Install a full"
            " static build — the owner's decision, never an automatic download."
        )
        return report
    if not report["hardware_encoder"]:
        fallback = report["software_encoder"] or "no usable encoder"
        report["notes"] = (
            f"no Quick Sync encoder in this build: assembly would use {fallback} on the CPU,"
            " which is slower on two cores but still ₹0"
        )
    report["available"] = True
    report["reason"] = _text(out.splitlines()[0] if out else "ffmpeg answered", 160)
    return report


def encode_check(
    env: ToolEnvironment | None = None,
    *,
    encoder: str = "",
    settings: Any = None,
) -> dict[str, Any]:
    """Actually run the encoder for a tenth of a second, and see whether a file comes out.

    ``ffmpeg -encoders`` proves a build was compiled with a codec, not that this machine's graphics
    driver will open it — the difference is exactly why Quick Sync reports are unreliable. This writes
    a throwaway file in a temporary directory and measures it back. Opt-in from the CLI, because it
    starts a process and touches disk; :func:`ffmpeg_report` remains read-only.
    """
    environment = env or ToolEnvironment.for_settings(settings)
    facts = ffmpeg_report(environment, settings=settings)
    chosen = _text(encoder, 40) or str(facts.get("encoder") or "")
    outcome: dict[str, Any] = {
        "tool": "ffmpeg",
        "encoder": chosen,
        "tested": False,
        "ok": False,
        "detail": "",
        "bytes": 0,
        "cost_inr": 0.0,
        "checked_at": environment.clock(),
    }
    if not facts.get("available") or not chosen:
        outcome["detail"] = str(facts.get("reason") or "no encoder to test")
        return outcome
    directory = Path(environment.temp_root()) / "lexbrief-video-probe"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"probe-{chosen}.mp4"
    argv = [
        facts["path"],
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=128x72:d=0.1",
        "-c:v",
        chosen,
        "-pix_fmt",
        "yuv420p",
        str(target),
    ]
    try:
        code, out, err = environment.run(argv)
    except Exception as exc:  # noqa: BLE001 - a probe must never take the caller down
        outcome["detail"] = f"the test encode could not be started: {type(exc).__name__}: {exc}"
        return outcome
    outcome["tested"] = True
    from lexbrief.creative import render as graphics  # local import: the file facts live there

    file = Path(str(target))
    outcome["bytes"] = file.stat().st_size if file.is_file() else 0
    facts_read = graphics.image_facts(file) if file.is_file() else {}
    if code == 0 and outcome["bytes"] > 0 and str(facts_read.get("kind") or "") in ("mp4", "mov"):
        outcome["ok"] = True
        outcome["detail"] = (
            f"{chosen} produced a {outcome['bytes']} B MP4 on this machine"
            + (
                f" ({facts_read.get('width')}x{facts_read.get('height')},"
                f" {facts_read.get('duration_seconds')}s read back from the file)"
                if facts_read.get("width")
                else ""
            )
        )
    else:
        outcome["detail"] = (
            f"{chosen} did not produce a usable file (exit {code}, {outcome['bytes']} B):"
            f" {_text(err or out, 240)}"
        )
        if chosen in HARDWARE_ENCODERS:
            outcome["fallback_hint"] = (
                f"fall back to {facts.get('software_encoder') or 'a software encoder'};"
                " the hardware route stays listed as unproven here"
            )
    try:
        if file.is_file():
            file.unlink()
        directory.rmdir()
    except OSError:
        pass
    return outcome


# --------------------------------------------------------------------------
# speech and transcription
# --------------------------------------------------------------------------


def voice_root(settings: Any = None) -> Path:
    """Where the owner puts Piper voice files: ``data/voices``, overridable by environment.

    A directory rather than a download list, because this platform does not choose voices for anyone:
    a voice is a person's recorded speech with its own licence, and §28's rule about model files is
    that they arrive by an owner's decision.
    """
    raw = os.environ.get("LEXBRIEF_VOICE_DIR", "").strip()
    if raw:
        return Path(raw)
    base = str(getattr(settings, "data_root", "") or "").strip() or "data"
    return Path(base) / "voices"


def model_root(settings: Any = None) -> Path:
    """Where the owner puts whisper.cpp model files: ``data/models``."""
    raw = os.environ.get("LEXBRIEF_MODEL_DIR", "").strip()
    if raw:
        return Path(raw)
    base = str(getattr(settings, "data_root", "") or "").strip() or "data"
    return Path(base) / "models"


def _files(directory: Path, patterns: tuple[str, ...]) -> list[Path]:
    if not directory.is_dir():
        return []
    found: list[Path] = []
    for pattern in patterns:
        found.extend(sorted(directory.glob(pattern)))
    return found


def piper_report(env: ToolEnvironment | None = None, *, settings: Any = None) -> dict[str, Any]:
    """Is Piper installed, and which voice files are on disk — with their licences still blank?

    ``voices[].commercial_use`` is ``"unknown"`` on purpose. Piper's engine is GPL-3.0 and grants
    nothing over a voice; the commercial-use question is answered by the voice's own model card, which
    this machine has not read. The owner answers it once per voice by recording the licence on the
    narration asset (:meth:`lexbrief.video.studio.narrate` registers a row, ``creative review`` closes
    it), and until then nothing about a voice may be described as cleared.
    """
    environment = env or ToolEnvironment.for_settings(settings)
    path = environment.which("piper")
    root = voice_root(settings)
    voices: list[dict[str, Any]] = []
    from lexbrief.creative import library  # local import: measurement lives with the media library

    for onnx in _files(root, ("*.onnx",)):
        pair = onnx.with_suffix(".json")
        facts = library.measure(onnx)
        voices.append(
            {
                "voice": onnx.stem,
                "path": str(onnx),
                "bytes": int(facts.get("bytes") or 0),
                "config": str(pair) if pair.is_file() else "",
                "licence": "",
                "commercial_use": "unknown",
                "rights_reviewed": False,
            }
        )
    report: dict[str, Any] = {
        "tool": "piper",
        "provider_id": "piper",
        "path": str(path) if path else "",
        "available": False,
        "voices": voices,
        "voice_dir": str(root),
        "version": "",
        "reason": "",
        "evidence": [f"which piper -> {path or 'not found'}", f"{len(voices)} voice file(s) in {root}"],
        "setup_hint": "",
        "cost_inr": 0.0,
        "checked_at": environment.clock(),
    }
    if not path:
        report["reason"] = "piper is not on PATH on this machine"
        report["setup_hint"] = (
            f"Not installed. Put a Piper build on PATH and drop its voices in {root}"
            " (an .onnx and its .json together). No model is downloaded here, and a voice is only"
            " used once its licence is recorded."
        )
        return report
    code, out, err = environment.run([str(path), "--version"])
    report["evidence"].append(f"piper --version -> exit {code}")
    report["version"] = parse_version(out or err) or _text(out or err, 80)
    if not voices:
        report["reason"] = f"piper is installed but {root} holds no .onnx voice"
        report["setup_hint"] = (
            f"Put a voice's .onnx and .json in {root}. Choose it from Piper's commercially usable"
            " voices — the engine's licence does not cover the recorded speech."
        )
        return report
    report["available"] = True
    report["reason"] = f"{len(voices)} voice(s) available to a locally installed piper"
    return report


def whisper_report(env: ToolEnvironment | None = None, *, settings: Any = None) -> dict[str, Any]:
    """Is whisper.cpp here, and is a model file on disk? Measured sizes only, never a quoted MB."""
    environment = env or ToolEnvironment.for_settings(settings)
    binary = environment.which("whisper-cli") or environment.which("whisper-cpp")
    root = model_root(settings)
    from lexbrief.creative import library

    models = []
    for model in _files(root, ("ggml-*.bin", "*.bin")):
        facts = library.measure(model)
        models.append(
            {
                "model": model.name,
                "path": str(model),
                "bytes": int(facts.get("bytes") or 0),
                "megabytes": round(int(facts.get("bytes") or 0) / (1024 * 1024), 1),
            }
        )
    report: dict[str, Any] = {
        "tool": "whisper-cpp",
        "provider_id": "whisper-cpp",
        "path": str(binary) if binary else "",
        "available": False,
        "models": models,
        "model_dir": str(root),
        "reason": "",
        "evidence": [
            f"which whisper-cli / whisper-cpp -> {binary or 'not found'}",
            f"{len(models)} model file(s) in {root}",
        ],
        "setup_hint": "",
        "cost_inr": 0.0,
        "checked_at": environment.clock(),
    }
    if not binary:
        report["reason"] = "whisper-cli / whisper-cpp is not on PATH on this machine"
        report["setup_hint"] = (
            f"Not installed. A ggml-org/whisper.cpp build plus a model in {root}. Subtitles this"
            " platform writes come from the storyboard's own timings and need neither."
        )
        return report
    if not models:
        report["reason"] = f"whisper.cpp is installed but {root} holds no ggml model file"
        report["setup_hint"] = f"Put a model file in {root}; none is downloaded automatically."
        return report
    report["available"] = True
    report["reason"] = (
        f"{binary.split(os.sep)[-1] if binary else 'whisper'} with {len(models)} model(s) on disk"
    )
    return report


# --------------------------------------------------------------------------
# the combined answer
# --------------------------------------------------------------------------


def capabilities(
    settings: Any = None,
    *,
    env: ToolEnvironment | None = None,
    conn: Any = None,
    include_check: bool = False,
) -> dict[str, Any]:
    """Every local video capability on one screen, with the routes each one unlocks.

    ``routes`` is the part the rest of the platform reads: ``draw`` (the browser that already draws
    cards), ``storyboard`` (no tool at all — text and timings), ``narrate`` (Piper), ``assemble``
    (FFmpeg), ``transcribe`` (whisper.cpp). A False is a state with a reason and a setup sentence, not
    a failure, so :func:`lexbrief.video.studio.render_video` can report what is missing instead of
    starting a render that cannot finish.

    ``conn``, when given, adds what the provider registry already knows about these same tools — its
    declared licence and quota next to the measurement, and no new probe.
    """
    environment = env or ToolEnvironment.for_settings(settings)
    from lexbrief.creative import render as graphics

    ff = ffmpeg_report(environment, settings=settings)
    pp = piper_report(environment, settings=settings)
    ws = whisper_report(environment, settings=settings)
    graphics_probe = graphics.probe(settings=settings)
    out: dict[str, Any] = {
        "ffmpeg": ff,
        "piper": pp,
        "whisper": ws,
        "graphics": graphics_probe,
        "routes": {
            "storyboard": True,  # text and arithmetic: no external tool is involved
            "draw": bool(graphics_probe.get("available")),
            "captions": True,  # subtitles are written from the storyboard's own timings
            "narrate": bool(pp.get("available")),
            "assemble": bool(ff.get("available")),
            "transcribe": bool(ws.get("available")),
        },
        "encoder": ff.get("encoder", ""),
        "hardware_encode": bool(ff.get("hardware_encoder")),
        "missing": [],
        "can_render": bool(ff.get("available")) and bool(graphics_probe.get("available")),
        "installed_by_this_platform": False,
        "cost_inr": 0.0,
        "checked_at": environment.clock(),
    }
    for report, route in ((ff, "assemble"), (pp, "narrate"), (ws, "transcribe")):
        if not report.get("available"):
            out["missing"].append(
                {
                    "tool": report["tool"],
                    "route": route,
                    "reason": report.get("reason", ""),
                    "setup_hint": report.get("setup_hint", ""),
                }
            )
    if not graphics_probe.get("available"):
        out["missing"].append(
            {
                "tool": "chromium-headless",
                "route": "draw",
                "reason": graphics_probe.get("reason", "no local renderer"),
                "setup_hint": "playwright install chromium — an owner decision, never automatic",
            }
        )
    if include_check and ff.get("available"):
        out["encode_check"] = encode_check(environment, settings=settings)
    if conn is not None:
        out["registry"] = registry_states(conn)
    return out


def registry_states(conn: Any) -> dict[str, dict[str, Any]]:
    """What the ``providers`` table says about these tools, read without probing.

    The registry's row is the last observation someone recorded, so it is shown beside today's
    measurement rather than instead of it — a stale ``unchecked`` row and a fresh binary are both
    worth seeing, and only the second one is a fact about right now.

    The declared licence and automation level come from :mod:`lexbrief.providers.catalogue`, not from
    the table: the table only ever stores what a check wrote there, and a licence is a claim someone
    read at a source, which belongs with its evidence rather than with a state.
    """
    from lexbrief.providers import catalogue

    rows: dict[str, dict[str, Any]] = {}
    placeholders = ", ".join("?" for _ in PROVIDER_IDS)
    for row in conn.execute(
        f"SELECT provider_id, label, capability, cost_model, state, detail, quota_reported,"
        f" manual_only, setup_hint, checked_at"
        f" FROM providers WHERE provider_id IN ({placeholders})",
        PROVIDER_IDS,
    ).fetchall():
        rows[str(row["provider_id"])] = dict(row)
    for provider_id in PROVIDER_IDS:
        try:
            spec = catalogue.spec_for(provider_id)
        except LookupError:
            continue
        row = rows.setdefault(
            provider_id,
            {
                "provider_id": provider_id,
                "label": spec.label,
                "capability": spec.capability,
                "state": "not_listed",
                "detail": "",
                "quota_reported": "",
                "manual_only": 0,
                "setup_hint": spec.setup_hint,
                "checked_at": "",
            },
        )
        row["licence"] = spec.licence
        row["automation"] = spec.automation
        row["cost_model"] = str(row.get("cost_model") or spec.cost_model)
        row["quota_documented"] = spec.quota_documented
        row["declared_source"] = spec.evidence
    return rows


def setup_steps(report: Mapping[str, Any]) -> list[str]:
    """The owner-facing sentences, in the order they unblock work. Empty means nothing is missing.

    Written as instructions rather than complaints: each one names the tool, what to do, and where it
    goes. No sentence here offers to do it for the owner, and none quotes a price.
    """
    steps: list[str] = []
    for item in report.get("missing") or []:
        head = f"{item.get('tool')}: {item.get('reason')}"
        hint = str(item.get("setup_hint") or "").strip()
        steps.append(f"{head} — {hint}" if hint else head)
    ffmpeg = dict(report.get("ffmpeg") or {})
    if ffmpeg.get("available") and not ffmpeg.get("hardware_encoder"):
        steps.append(
            str(ffmpeg.get("notes") or "no hardware encoder listed; assembly uses the CPU")
        )
    return steps


def render_markdown(report: Mapping[str, Any]) -> str:
    """The probe answer as readable text, with the same numbers the dict carries."""
    ffmpeg = dict(report.get("ffmpeg") or {})
    piper = dict(report.get("piper") or {})
    whisper = dict(report.get("whisper") or {})
    graphics = dict(report.get("graphics") or {})
    routes = dict(report.get("routes") or {})
    lines = ["# Video tool report", ""]
    lines.append(f"checked at: {report.get('checked_at', '')}")
    lines.append(f"cost: ₹{float(report.get('cost_inr') or 0.0):.2f}")
    lines.append("")

    def row(label: str, ok: bool, detail: str) -> str:
        return f"- {label}: {'**available**' if ok else 'unavailable'} — {detail}"

    lines.append(
        row(
            "FFmpeg",
            bool(ffmpeg.get("available")),
            str(ffmpeg.get("version") or ffmpeg.get("reason") or "not answered"),
        )
    )
    if ffmpeg.get("encoders"):
        lines.append(f"  encoders listed: {', '.join(ffmpeg['encoders'])}")
        lines.append(f"  chosen encoder: {ffmpeg.get('encoder') or 'none'}")
    if ffmpeg.get("path"):
        lines.append(f"  binary: {ffmpeg['path']}")
    lines.append(
        row(
            "Piper",
            bool(piper.get("available")),
            str(piper.get("reason") or "") or "answers",
        )
    )
    for voice in piper.get("voices") or []:
        lines.append(
            f"  voice {voice['voice']}: {voice['bytes']} B, licence {voice['licence'] or 'not recorded'},"
            f" commercial use {voice['commercial_use']}"
        )
    lines.append(
        row(
            "whisper.cpp",
            bool(whisper.get("available")),
            str(whisper.get("reason") or "") or "answers",
        )
    )
    for model in whisper.get("models") or []:
        lines.append(f"  model {model['model']}: {model['megabytes']} MB")
    lines.append(
        row(
            "Local renderer",
            bool(graphics.get("available")),
            str(graphics.get("detail") or graphics.get("reason") or ""),
        )
    )
    check = dict(report.get("encode_check") or {})
    if check:
        lines.append(
            f"- test encode with {check.get('encoder')}: {'ok' if check.get('ok') else 'did not work'}"
            f" — {check.get('detail')}"
        )
    lines.append("")
    lines.append(
        "routes: "
        + ", ".join(
            f"{name}={'yes' if routes.get(name) else 'no'}"
            for name in ("storyboard", "draw", "captions", "narrate", "assemble", "transcribe")
        )
    )
    steps = setup_steps(report)
    if steps:
        lines.append("")
        lines.append("## What the owner has to decide")
        lines.extend(f"- {step}" for step in steps)
    else:
        lines.append("")
        lines.append("Nothing is missing: every route above is measured on this machine.")
    return "\n".join(lines)
