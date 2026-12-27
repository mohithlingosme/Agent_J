"""Phase 5: media production — voice-over states, provenance, render worker, profiles, thumbnails.

Covers MB5-01..MB5-06 and the media JSON routes added to the Studio API:

* MB5-01: the TTS provider abstraction answers ``unconfigured`` / ``unavailable`` / ``ready``
  honestly; narration is only synthesised through a provider that is actually present, and a
  synthesised file is registered as a ``voice_over`` asset with an empty licence and
  ``rights_reviewed=False`` (a voice is licensed by its own model card, never by this platform).
* MB5-02: every external asset must state source, licence basis, restrictions, acquisition date
  and permitted uses before its provenance is complete; local assets get a generated record;
  assets link to campaigns, and the library supports search, filters and preview.
* MB5-03: renders are queued in the existing ``jobs`` table (never executed inside a web
  request), leased with attempts, idempotent by key, deferred honestly without FFmpeg, and
  finished with a QC report measured from the file header and stored rows.
* MB5-04: the two export profiles (16:9 documentary, 9:16 short) validate strictly; thumbnails
  are drawn through the existing graphics renderer and registered as ``thumbnail`` assets.
* MB5-05: the FFmpeg status is available/unavailable with evidence, and a rendered file is
  probed from its own header; nothing is encoded on this machine when the tool is absent.
* MB5-06: the Remotion decision is recorded — not adopted, never installed automatically, with
  its licence note and the owner confirmation it would need.

The seams are the existing ones: an injected :class:`lexbrief.video.tools.ToolEnvironment`
replaces the laptop's tool discovery, a runner writes a standard WAV or a real MP4-header file in
place of the codec, and an autouse fixture replaces the browser with a measurable PNG. A synthetic
film is a real MP4 header the library's own reader parses, so the probe and QC run on bytes.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import struct
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.creative import library
from lexbrief.creative import studio as creative_studio
from lexbrief.jobs import JobStore
from lexbrief.media import assets as media_assets
from lexbrief.media import profiles as media_profiles
from lexbrief.media import remotion, tts, worker
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import connect
from lexbrief.studio import campaigns
from lexbrief.video import studio as video_studio
from lexbrief.video import tools

NOW = "2026-12-12T09:00:00+00:00"
LATER = "2026-12-12T09:05:00+00:00"
RETRY = "2026-12-12T09:36:00+00:00"
ITEM_ID = "itm_media0001"
BRIEF_ID = "brf_media0001"
EVENT_ID = "evt_media0001"
FORMAT_ID = "explainer-90s"
VERTICAL_ID = "shorts-45s"
PASSWORD = "correct horse battery"

HEADLINE = "Supreme Court hearing on environmental penalties"
LEAD = "The court examined how much industry owes when it crosses pollution limits."
BODY = (
    "A bench of two judges heard argument for four hours. The written order is expected"
    " within two weeks and will be watched by every regulated plant in the state."
)
HAPPENED = (
    "A bench of two judges heard argument for four hours on how a penalty is calculated. The question"
    " was what a violation cycle is worth once a plant has passed its limit, and how interest runs"
    " while a state waits for the money it is owed."
)
MATTERS = "The formula decides what the next set of cases will be ordered to pay."
POINTS = [
    "Penalties are assessed per violation cycle.",
    "States may recover interest on a delayed payment.",
    "Regulators file a compliance report each month.",
]


# -- material --------------------------------------------------------------


def png_bytes(width: int = 1280, height: int = 720) -> bytes:
    """A PNG header the library can measure; the pixel body is nobody's business here."""
    ihdr = struct.pack(">IIBBBBB", int(width), int(height), 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + ihdr
        + (0).to_bytes(4, "big")
        + b"IEND"
    )


def _box(tag: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + tag + body


def mp4_bytes(width: int, height: int, seconds: float, timescale: int = 1000) -> bytes:
    """An MP4 header stating the size and length it will be probed against."""
    mvhd = _box(
        b"mvhd",
        b"\x00\x00\x00\x00"
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + int(timescale).to_bytes(4, "big")
        + int(round(seconds * timescale)).to_bytes(4, "big")
        + b"\x00" * 40,
    )
    tkhd = _box(
        b"tkhd",
        b"\x00\x00\x00\x00"
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (1).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (0).to_bytes(8, "big")
        + (0).to_bytes(2, "big") * 4
        + b"\x00" * 36
        + (int(width) << 16).to_bytes(4, "big")
        + (int(height) << 16).to_bytes(4, "big"),
    )
    ftyp = _box(b"ftyp", b"isom" + b"\x00\x00\x02\x00" + b"isomiso2")
    return ftyp + _box(b"moov", mvhd + tkhd) + b"\x00" * 4096


def wav_bytes(seconds: float = 0.2, rate: int = 8000) -> bytes:
    """A small, real RIFF/WAVE file written with the standard library's wave module."""
    frames = max(1, int(rate * float(seconds)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


def shot(html, width, height, scale, timeout) -> bytes:
    """The browser seam: PNG bytes of the size the renderer asked for."""
    ratio = int(scale) or 1
    return png_bytes(int(width) * ratio, int(height) * ratio)


def caps(*, available: bool = True, encoders: tuple[str, ...] = ("libx264", "aac")) -> dict:
    """A tool report in the shape :func:`lexbrief.video.tools.capabilities` returns."""
    working = bool(available and encoders)
    return {
        "routes": {
            "storyboard": True,
            "draw": True,
            "captions": True,
            "narrate": False,
            "assemble": working,
            "transcribe": False,
        },
        "ffmpeg": {
            "available": working,
            "path": r"C:\tools\ffmpeg\bin\ffmpeg.exe" if available else "",
            "version": "ffmpeg version 7.1" if available else "",
            "encoders": list(encoders),
            "encoder": "libx264" if working else "",
            "reason": "ffmpeg answered" if available else "ffmpeg is not on PATH on this machine",
            "setup_hint": "" if available else "Approve and install a static FFmpeg build.",
        },
        "piper": {"available": False},
        "whisper": {"available": False},
        "graphics": {"available": True},
        "missing": [] if available else [{"tool": "ffmpeg", "route": "assemble", "reason": "not on PATH"}],
        "encoder": "libx264" if working else "",
        "can_render": True,
        "installed_by_this_platform": False,
        "cost_inr": 0.0,
    }


PRESENT_CAPS = caps(available=True)


def ffmpeg_shaped_runner(width: int | None = None, height: int | None = None):
    """A seam that behaves like FFmpeg: it writes the file at the address it was handed."""
    calls: list[list[str]] = []

    def runner(argv, timeout):
        calls.append(list(argv))
        joined = " ".join(str(item) for item in argv)
        match = re.search(r"pad=(\d+):(\d+)", joined)
        if width and height:
            canvas = (int(width), int(height))
        elif match:
            canvas = (int(match.group(1)), int(match.group(2)))
        else:
            canvas = (1280, 720)
        seconds = sum(
            float(value)
            for flag, value in zip(argv, argv[1:])
            if flag == "-t" and re.fullmatch(r"\d+(\.\d+)?", str(value))
        )
        Path(str(argv[-1])).write_bytes(mp4_bytes(*canvas, seconds or 1.0))
        return (0, "", "")

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


def piper_shaped_runner():
    """A seam that behaves like Piper: it writes a WAV to the ``--output_file`` it was handed."""
    calls: list[tuple[list[str], str, float]] = []

    def runner(argv, text, timeout):
        calls.append((list(argv), text, timeout))
        target = Path(argv[argv.index("--output_file") + 1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(wav_bytes(0.2))
        return (0, "", "")

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


def env_absent(tmp_path, *, now: str = NOW) -> tools.ToolEnvironment:
    """No tool on PATH at all."""
    return tools.ToolEnvironment(
        which=lambda name: None,
        run=lambda argv: (127, "", "not found"),
        environ={},
        clock=lambda: now,
        temp_root=lambda: str(tmp_path),
    )


def env_with_piper(tmp_path, *, now: str = NOW) -> tools.ToolEnvironment:
    def which(name):
        return "/fake/bin/piper" if name == "piper" else None

    def run(argv):
        return (0, "piper version 1.2.3", "")

    return tools.ToolEnvironment(
        which=which, run=run, environ={}, clock=lambda: now, temp_root=lambda: str(tmp_path)
    )


def env_with_ffmpeg(tmp_path, *, now: str = NOW) -> tools.ToolEnvironment:
    encoders_out = (
        "Encoders:\n"
        " V..... = Video\n"
        " ------\n"
        " V....D libx264              H.264 / AVC\n"
        " A....D aac                  AAC\n"
    )

    def which(name):
        if name == "ffmpeg":
            return "/fake/bin/ffmpeg"
        if name == "ffprobe":
            return "/fake/bin/ffprobe"
        return None

    def run(argv):
        if "-encoders" in argv:
            return (0, encoders_out, "")
        return (0, "ffmpeg version 7.1-fake Copyright (c) 2000-2025", "")

    return tools.ToolEnvironment(
        which=which, run=run, environ={}, clock=lambda: now, temp_root=lambda: str(tmp_path)
    )


def env_with_node(tmp_path, *, now: str = NOW) -> tools.ToolEnvironment:
    def which(name):
        if name == "node":
            return "/usr/local/bin/node"
        if name == "npx":
            return "/usr/local/bin/npx"
        return None

    return tools.ToolEnvironment(
        which=which,
        run=lambda argv: (0, "v22.0.0", ""),
        environ={},
        clock=lambda: now,
        temp_root=lambda: str(tmp_path),
    )


def _audits(conn, action: str) -> int:
    return int(
        conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = ?", (action,)).fetchone()[0]
    )


def _seed_article(
    connection,
    *,
    item_id: str = ITEM_ID,
    brief_id: str = BRIEF_ID,
    event_id: str = EVENT_ID,
    now: str = NOW,
) -> None:
    """One stored article the video and thumbnail paths can read — the insert order honours the FKs."""
    connection.execute(
        "INSERT INTO events (event_id, domain, title, created_at, updated_at)"
        " VALUES (?, 'courts', ?, ?, ?)",
        (event_id, HEADLINE, now, now),
    )
    connection.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead, body,"
        " what_happened, why_it_matters, key_points_json, context_json, source_count, word_count,"
        " created_at, updated_at) VALUES (?, ?, 'deepseek-r1', 'v3', 'pending', ?, ?, ?, ?, ?, ?, '{}',"
        " 3, 320, ?, ?)",
        (
            brief_id,
            event_id,
            HEADLINE,
            LEAD,
            BODY,
            HAPPENED,
            MATTERS,
            json.dumps(POINTS),
            now,
            now,
        ),
    )
    connection.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, brief_id, event_id,"
        " current_version, locked, created_at, updated_at) VALUES (?, 'brief', 'courts', ?,"
        " 'media-test', 'editing', ?, ?, 1, 0, ?, ?)",
        (item_id, HEADLINE, brief_id, event_id, now, now),
    )
    connection.commit()


# -- fixtures --------------------------------------------------------------


@pytest.fixture()
def settings(tmp_path):
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        reports_root=tmp_path / "reports",
        logs_root=tmp_path / "logs",
        min_free_ram_mb=0,
    )


@pytest.fixture()
def db():
    """The real schema with one stored article; in-memory so nothing touches the owner's data."""
    connection = connect(":memory:")
    _seed_article(connection)
    yield connection
    connection.close()


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    """Run from the test's own directory and keep the voice folder out of the repository."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEXBRIEF_VOICE_DIR", str(tmp_path / "voices"))


@pytest.fixture(autouse=True)
def browser_replaced_by_a_measurable_png(monkeypatch):
    """No test launches a browser: only the screenshot call is replaced, with PNG bytes."""
    from lexbrief.creative import render

    def fake_shot(html, width, height, scale, timeout):
        ratio = int(scale) or 1
        return png_bytes(int(width) * ratio, int(height) * ratio)

    monkeypatch.setattr(render, "_chromium_shot", fake_shot)


def _write_voice(tmp_path, name: str = "en_test") -> Path:
    root = tmp_path / "voices"
    root.mkdir(parents=True, exist_ok=True)
    model = root / f"{name}.onnx"
    model.write_bytes(b"fake onnx voice model bytes")
    (root / f"{name}.json").write_text(json.dumps({"dataset": "test"}), encoding="utf-8")
    return model


def _register_external(
    settings,
    db,
    tmp_path,
    *,
    name: str = "stock.png",
    provider: str = "unsplash",
    role: str = "other",
    width: int = 640,
    height: int = 360,
    now: str = NOW,
):
    folder = Path(settings.media_root) / "library"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(png_bytes(width, height))
    return library.register_asset(
        db,
        path,
        item_id=ITEM_ID,
        role=role,
        provider=provider,
        licence="Unsplash License" if provider == "unsplash" else f"{provider.title()} License",
        licence_url=f"https://example.test/{provider}/license",
        attribution="Photo by A",
        rights_reviewed=False,
        settings=settings,
        now=now,
    )


# ==========================================================================
# MB5-01 — TTS provider abstraction
# ==========================================================================


def test_tts_without_a_provider_is_unconfigured_and_refuses_without_faking_audio(
    tmp_path, settings, db
):
    report = tts.provider_states(settings, env=env_absent(tmp_path))
    assert report["state"] == tts.STATE_UNCONFIGURED == "unconfigured"
    assert report["can_synthesize"] is False
    assert report["state_label"] == "No voice-over provider configured"
    piper = report["providers"][0]
    assert piper["provider_id"] == "piper" and piper["local"] is True
    assert piper["state"] == "unconfigured" and piper["installed"] is False
    assert piper["voices"] == [] and piper["voice_count"] == 0
    assert report["missing"] and report["missing"][0]["state"] == "unconfigured"
    option = report["local_voice_option"]
    assert option["provider_id"] == "piper" and "LEXBRIEF_VOICE_DIR" in option["voice_location"]
    assert "GPL-3.0" in option["engine_licence"]
    assert "zero-cost" in report["cloud_tts"]
    assert report["cost_inr"] == 0.0

    result = tts.synthesize(
        db,
        "The court listed the matter for Tuesday.",
        item_id=ITEM_ID,
        settings=settings,
        env=env_absent(tmp_path),
        now=NOW,
    )
    assert result["kind"] == "tts-attempt"
    assert result["status"] == "unconfigured"
    assert result["created"] is False
    assert result["audio_path"] == "" and result["asset"] is None
    assert "piper is not on PATH" in result["reason"]
    assert result["setup_hint"]
    assert result["cost_inr"] == 0.0
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0
    assert list(tmp_path.rglob("*.wav")) == []


def test_tts_installed_without_a_voice_is_unavailable(tmp_path, settings, db):
    report = tts.provider_states(settings, env=env_with_piper(tmp_path))
    assert report["state"] == "unavailable"
    assert report["can_synthesize"] is False
    assert report["state_label"] == "Voice-over provider unavailable"
    piper = report["providers"][0]
    assert piper["state"] == "unavailable" and piper["installed"] is True
    assert piper["path"] == "/fake/bin/piper"
    assert piper["voices"] == []
    result = tts.synthesize(
        db,
        "Narration text",
        item_id=ITEM_ID,
        settings=settings,
        env=env_with_piper(tmp_path),
        now=NOW,
    )
    assert result["status"] == "unavailable" and result["created"] is False
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0


def test_tts_ready_provider_synthesizes_and_registers_a_voice_over_asset(tmp_path, settings, db):
    model = _write_voice(tmp_path)
    env = env_with_piper(tmp_path)
    report = tts.provider_states(settings, env=env)
    assert report["state"] == tts.STATE_READY == "ready"
    assert report["can_synthesize"] is True and report["missing"] == []
    piper = report["providers"][0]
    assert piper["voice_count"] == 1
    voice = piper["voices"][0]
    assert voice["voice"] == "en_test" and voice["path"] == str(model)
    assert voice["licence"] == ""
    assert voice["commercial_use"] == "unknown"
    assert voice["rights_reviewed"] is False

    runner = piper_shaped_runner()
    spoken = "  The court listed the matter for Tuesday.  "
    clean = spoken.strip()
    result = tts.synthesize(
        db,
        spoken,
        voice="en_test",
        project_id="vid_demo",
        item_id=ITEM_ID,
        settings=settings,
        env=env,
        runner=runner,
        now=NOW,
    )
    assert result["status"] == "ready" and result["state"] == "ready"
    assert result["created"] is True and result["cost_inr"] == 0.0
    assert len(runner.calls) == 1
    argv, sent_text, _timeout = runner.calls[0]
    assert sent_text == clean
    assert argv[0] == "/fake/bin/piper"
    assert argv[argv.index("--model") + 1] == str(model)
    assert argv[argv.index("--output_file") + 1] == result["audio_path"]

    audio = Path(result["audio_path"])
    assert audio.is_file() and audio.suffix == ".wav"
    assert Path(settings.media_root).resolve() in audio.resolve().parents

    asset = result["asset"]
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    assert asset["asset_id"] == deterministic_id(
        "aud", "voice_over", ITEM_ID, "vid_demo", "en_test", digest
    )
    assert asset["role"] == "voice_over" and "voice_over" in library.ROLES
    assert asset["kind"] == "wav" and asset["provider"] == "piper"
    assert asset["licence"] == "" and asset["rights_reviewed"] is False
    assert asset["duration_seconds"] > 0
    detail = asset["detail"]
    assert detail["provenance"]["external"] is False
    assert detail["project_id"] == "vid_demo"
    assert detail["voice"] == "en_test"
    assert detail["text_sha256"] == digest and detail["text_chars"] == len(clean)
    assert detail["requested_by"] == "owner"

    # The same text, voice and project address the same row: a retry updates, it does not duplicate.
    again = tts.synthesize(
        db,
        clean,
        voice="en_test",
        project_id="vid_demo",
        item_id=ITEM_ID,
        settings=settings,
        env=env,
        runner=runner,
        now=LATER,
    )
    assert again["status"] == "ready" and again["created"] is False
    assert again["asset"]["asset_id"] == asset["asset_id"]
    assert again["asset"]["action"] == "updated"
    count = db.execute(
        "SELECT COUNT(*) FROM media_assets WHERE role = 'voice_over'"
    ).fetchone()[0]
    assert count == 1

    # With one voice on disk the name may be omitted.
    single = tts.synthesize(
        db,
        "A second line of narration.",
        item_id=ITEM_ID,
        settings=settings,
        env=env,
        runner=runner,
        now=LATER,
    )
    assert single["status"] == "ready" and single["created"] is True
    assert single["asset"]["model"] == "en_test"


def test_tts_bad_input_unknown_voice_and_failed_runner_leave_no_rows(tmp_path, settings, db):
    with pytest.raises(tts.TTSError) as empty:
        tts.synthesize(db, "   ", settings=settings, env=env_absent(tmp_path))
    assert empty.value.code == "invalid_request"
    with pytest.raises(tts.TTSError):
        tts.synthesize(
            db, "x" * 20001, settings=settings, env=env_absent(tmp_path), now=NOW
        )

    _write_voice(tmp_path, "en_test")
    env = env_with_piper(tmp_path)
    with pytest.raises(tts.TTSError) as unknown:
        tts.synthesize(
            db,
            "Narration",
            voice="fr_unknown",
            item_id=ITEM_ID,
            settings=settings,
            env=env,
            runner=piper_shaped_runner(),
            now=NOW,
        )
    assert "en_test" in str(unknown.value)

    def failing_runner(argv, text, timeout):
        return (1, "", "voice model is corrupt")

    failed = tts.synthesize(
        db,
        "Narration that fails",
        voice="en_test",
        item_id=ITEM_ID,
        settings=settings,
        env=env,
        runner=failing_runner,
        now=NOW,
    )
    assert failed["status"] == "failed" and failed["created"] is False
    assert failed["audio_path"] == "" and failed["asset"] is None
    assert "voice model is corrupt" in failed["reason"]
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0

    # Two voices on disk and no name is ambiguous, not a guess.
    _write_voice(tmp_path, "en_second")
    with pytest.raises(tts.TTSError) as ambiguous:
        tts.synthesize(
            db,
            "Which voice?",
            item_id=ITEM_ID,
            settings=settings,
            env=env,
            runner=piper_shaped_runner(),
            now=NOW,
        )
    assert "choose one of the voices" in str(ambiguous.value)
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0


# ==========================================================================
# MB5-02 — asset provenance, new types, campaigns, search and preview
# ==========================================================================


def test_external_asset_needs_all_five_provenance_fields_and_survives_re_registration(
    settings, db, tmp_path
):
    asset = _register_external(settings, db, tmp_path)
    asset_id = asset["asset_id"]
    assert media_assets.is_external(asset) is True
    assert media_assets.provenance_of(asset) == {}
    assert media_assets.provenance_missing(asset) == list(media_assets.PROVENANCE_FIELDS)
    assert media_assets.provenance_complete(asset) is False
    with pytest.raises(media_assets.MediaError) as refused:
        media_assets.require_provenance(db, asset_id)
    assert refused.value.code == "provenance_required"

    with pytest.raises(media_assets.MediaError) as partial:
        media_assets.record_provenance(
            db,
            asset_id,
            source="Unsplash photo 42",
            licence_basis="Unsplash License",
            now=NOW,
        )
    assert partial.value.code == "provenance_required"
    for field in ("restrictions", "acquired_at", "permitted_uses"):
        assert field in str(partial.value)
    assert media_assets.provenance_of(library.get_asset(db, asset_id)) == {}
    assert _audits(db, "media.asset.provenance_recorded") == 0

    updated = media_assets.record_provenance(
        db,
        asset_id,
        source="Unsplash photo 42",
        licence_basis="Unsplash License",
        restrictions="editorial use, no resale",
        acquired_at="2026-12-10",
        permitted_uses="video background; thumbnail",
        actor="owner",
        now=NOW,
    )
    record = media_assets.provenance_of(updated)
    assert record["source"] == "Unsplash photo 42"
    assert record["licence_basis"] == "Unsplash License"
    assert record["restrictions"] == "editorial use, no resale"
    assert record["acquired_at"] == "2026-12-10"
    assert record["permitted_uses"] == ["video background", "thumbnail"]
    assert record["external"] is True
    assert record["recorded_by"] == "owner" and record["recorded_at"] == NOW
    assert media_assets.provenance_complete(updated) is True
    assert media_assets.require_provenance(db, asset_id)["asset_id"] == asset_id
    assert _audits(db, "media.asset.provenance_recorded") == 1

    # Re-registering the same file (a retry) must not wipe the recorded provenance.
    again = library.register_asset(
        db,
        asset["path"],
        item_id=ITEM_ID,
        role="other",
        provider="unsplash",
        settings=settings,
        now=LATER,
    )
    assert again["asset_id"] == asset_id and again["action"] == "updated"
    assert media_assets.provenance_complete(again) is True
    assert media_assets.provenance_of(again)["source"] == "Unsplash photo 42"

    # A locally drawn asset is not external and is complete by construction.
    local_path = Path(settings.media_root) / "drawn.png"
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(png_bytes(320, 320))
    local = library.register_asset(
        db,
        local_path,
        item_id=ITEM_ID,
        role="thumbnail",
        provider="local-graphics",
        detail=media_assets.generated_provenance(
            "local-graphics",
            source="drawn on this machine",
            licence_basis=creative_studio.LOCAL_LICENCE,
            permitted_uses=("thumbnail",),
        ),
        settings=settings,
        now=NOW,
    )
    assert media_assets.is_external(local) is False
    assert media_assets.provenance_missing(local) == []
    assert media_assets.provenance_complete(local) is True
    assert media_assets.require_provenance(db, local["asset_id"])["asset_id"] == local["asset_id"]

    with pytest.raises(media_assets.MediaError) as missing:
        media_assets.record_provenance(db, "ast_missing", source="x", now=NOW)
    assert missing.value.code == "not_found"


def test_asset_campaign_link_search_filters_preview_and_report(settings, db, tmp_path):
    external = _register_external(settings, db, tmp_path, name="stock.png", provider="unsplash")
    media_assets.record_provenance(
        db,
        external["asset_id"],
        source="Unsplash photo 42",
        licence_basis="Unsplash License",
        restrictions="editorial use, no resale",
        acquired_at="2026-12-10",
        permitted_uses="video background, thumbnail",
        now=NOW,
    )
    unrecorded = _register_external(settings, db, tmp_path, name="other.png", provider="pexels")
    local_path = Path(settings.media_root) / "chart.png"
    local_path.write_bytes(png_bytes(400, 300))
    local = library.register_asset(
        db,
        local_path,
        item_id=ITEM_ID,
        role="chart",
        provider="local-graphics",
        detail=media_assets.generated_provenance(
            "local-graphics",
            source="chart drawn on this machine",
            licence_basis=creative_studio.LOCAL_LICENCE,
            permitted_uses=("chart",),
        ),
        settings=settings,
        now=NOW,
    )
    caption_path = Path(settings.media_root) / "cues" / "captions.srt"
    caption_path.parent.mkdir(parents=True, exist_ok=True)
    caption_path.write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nFirst line\n\n"
        "2\n00:00:01,500 --> 00:00:03,000\nSecond line\n",
        encoding="utf-8",
    )
    captions = library.register_asset(
        db,
        caption_path,
        item_id=ITEM_ID,
        role="captions",
        provider="ffmpeg",
        settings=settings,
        now=NOW,
    )
    assert captions["kind"] == "srt"

    # The new roles exist in both the library and the media asset catalogue.
    for role, spec in media_assets.NEW_ASSET_TYPES.items():
        assert role in library.ROLES
        assert spec["label"] and spec["kind"] and spec["platform"]
    assert set(media_assets.NEW_ASSET_TYPES) == {"voice_over", "captions", "video_export"}
    assert media_assets.NEW_ASSET_TYPES["video_export"]["kind"] == "mp4"

    campaign = campaigns.create_campaign(db, title="Environmental penalties explainer", actor="owner")
    db.commit()
    campaign_id = campaign["campaign_id"]
    assert campaign_id.startswith("cmp_")

    with pytest.raises(media_assets.MediaError) as no_campaign:
        media_assets.link_campaign(db, external["asset_id"], "cmp_missing", now=NOW)
    assert no_campaign.value.code == "not_found"

    linked = media_assets.link_campaign(db, external["asset_id"], campaign_id, now=NOW)
    assert media_assets.campaign_of(linked) == campaign_id
    assert media_assets.campaign_of(library.get_asset(db, external["asset_id"])) == campaign_id
    assert _audits(db, "media.asset.campaign_linked") == 1
    assert [a["asset_id"] for a in media_assets.assets_for_campaign(db, campaign_id)] == [
        external["asset_id"]
    ]
    assert [
        a["asset_id"] for a in media_assets.search_assets(db, campaign_id=campaign_id)
    ] == [external["asset_id"]]

    # Search and filters
    ids = lambda items: {a["asset_id"] for a in items}  # noqa: E731
    assert ids(media_assets.search_assets(db, role="captions")) == {captions["asset_id"]}
    assert len(media_assets.search_assets(db, kind="png")) == 3
    assert ids(media_assets.search_assets(db, provider="unsplash")) == {external["asset_id"]}
    assert ids(media_assets.search_assets(db, query="unsplash photo")) == {external["asset_id"]}
    assert ids(media_assets.search_assets(db, query="drawn chart")) == {local["asset_id"]}
    assert ids(media_assets.search_assets(db, query=campaign_id)) == {external["asset_id"]}
    assert ids(media_assets.search_assets(db, provenance="missing")) == {unrecorded["asset_id"]}
    assert ids(media_assets.search_assets(db, provenance="external")) == {
        external["asset_id"],
        unrecorded["asset_id"],
    }
    assert ids(media_assets.search_assets(db, provenance="local")) == {
        local["asset_id"],
        captions["asset_id"],
    }
    assert ids(media_assets.search_assets(db, provenance="complete")) == {
        external["asset_id"],
        local["asset_id"],
        captions["asset_id"],
    }
    assert len(media_assets.search_assets(db, rights_reviewed=False)) == 4
    assert media_assets.search_assets(db, rights_reviewed=True) == []
    assert media_assets.search_assets(db, provenance="missing", limit=1) and len(
        media_assets.search_assets(db, provenance="external", limit=1)
    ) == 1

    # Preview: metadata, provenance flags and caption text, without rendering anything.
    caption_preview = media_assets.preview_asset(db, captions["asset_id"], settings=settings)
    assert caption_preview["preview_type"] == "text" and caption_preview["file_exists"] is True
    assert "First line" in caption_preview["text_preview"]
    assert caption_preview["external"] is False and caption_preview["provenance_complete"] is True
    image_preview = media_assets.preview_asset(db, external["asset_id"], settings=settings)
    assert image_preview["preview_type"] == "image"
    assert image_preview["width"] == 640 and image_preview["height"] == 360
    assert image_preview["external"] is True and image_preview["provenance_complete"] is True
    assert image_preview["provenance_missing"] == []
    assert image_preview["campaign_id"] == campaign_id
    missing_preview = media_assets.preview_asset(db, unrecorded["asset_id"], settings=settings)
    assert missing_preview["provenance_complete"] is False
    assert len(missing_preview["provenance_missing"]) == 5
    with pytest.raises(media_assets.MediaError) as gone:
        media_assets.preview_asset(db, "ast_missing", settings=settings)
    assert gone.value.code == "not_found"

    report = media_assets.provenance_report(db)
    assert report["total"] == 4
    assert report["external"] == 2 and report["local"] == 2
    assert report["external_complete"] == 1 and report["external_missing"] == 1
    assert report["missing_asset_ids"] == [unrecorded["asset_id"]]
    assert report["with_campaign"] == 1
    assert report["by_role"] == {"other": 2, "chart": 1, "captions": 1}
    assert set(report["new_asset_types"]) == {"voice_over", "captions", "video_export"}

    cleared = media_assets.link_campaign(db, external["asset_id"], "", now=LATER)
    assert media_assets.campaign_of(cleared) == ""
    assert media_assets.assets_for_campaign(db, campaign_id) == []
    assert _audits(db, "media.asset.campaign_linked") == 2


# ==========================================================================
# MB5-04 — export profiles and thumbnails
# ==========================================================================


def test_export_profiles_cover_16x9_and_9x16_and_validate_every_field():
    items = media_profiles.list_profiles()
    assert [item["profile_id"] for item in items] == ["documentary_16x9", "short_9x16"]
    by_id = {item["profile_id"]: item for item in items}
    wide = by_id["documentary_16x9"]
    vertical = by_id["short_9x16"]
    assert (wide["aspect"], wide["width"], wide["height"]) == ("16:9", 1280, 720)
    assert (vertical["aspect"], vertical["width"], vertical["height"]) == ("9:16", 1080, 1920)
    for item in items:
        assert item["fps"] == 30 and item["caption_style"] == "srt"
        assert item["container"] == "mp4"
        assert item["video_codec"] == "h264" and item["audio_codec"] == "aac"
        assert item["audio_loudness_lufs"] == -14.0
        assert item["thumbnail_template"] in ("wide", "story")
    assert wide["thumbnail_template"] == "wide" and vertical["thumbnail_template"] == "story"

    tuned = media_profiles.resolve_profile(
        "documentary_16x9",
        {"fps": 25, "width": 1920, "height": 1080, "audio_loudness_lufs": -16},
    )
    assert tuned["fps"] == 25 and (tuned["width"], tuned["height"]) == (1920, 1080)
    assert tuned["audio_loudness_lufs"] == -16.0
    assert tuned["profile_id"] == "documentary_16x9"
    # An override cannot rename the profile.
    renamed = media_profiles.resolve_profile("short_9x16", {"profile_id": "other"})
    assert renamed["profile_id"] == "short_9x16"
    assert media_profiles.resolve_profile("short_9x16") == media_profiles.get_profile(
        "short_9x16"
    )

    cases = [
        ("documentary_16x9", {"width": 100}, "width must be between 320 and 3840"),
        ("documentary_16x9", {"aspect": "4:3"}, "aspect must be one of 16:9, 9:16"),
        ("documentary_16x9", {"fps": 120}, "fps must be between 15 and 60"),
        ("documentary_16x9", {"caption_style": "burned_in"}, "caption_style must be one of"),
        (
            "documentary_16x9",
            {"audio_bitrate_kbps": 500},
            "audio_bitrate_kbps must be between 64 and 320",
        ),
        (
            "documentary_16x9",
            {"audio_loudness_lufs": -50},
            "audio_loudness_lufs must be between -30 and -8",
        ),
        ("documentary_16x9", {"width": 800, "height": 1000}, "wider than it is tall"),
        ("short_9x16", {"width": 1920, "height": 1080}, "taller than it is wide"),
        ("documentary_16x9", {"preset": "turbo"}, "preset must be one of"),
        ("documentary_16x9", {"extra": 1}, "unknown field(s): extra"),
        ("documentary_16x9", {"container": "mov"}, "container must be one of mp4"),
        ("documentary_16x9", {"video_codec": "vp9"}, "video_codec must be one of h264"),
        ("documentary_16x9", {"thumbnail_template": "square"}, "thumbnail_template must be"),
        ("documentary_16x9", {"width": True}, "width must be a whole number, not a boolean"),
    ]
    for profile_id, overrides, needle in cases:
        with pytest.raises(media_profiles.ProfileError) as caught:
            media_profiles.resolve_profile(profile_id, overrides)
        assert needle in str(caught.value), (overrides, str(caught.value))
        assert caught.value.errors

    with pytest.raises(media_profiles.ProfileError) as unknown_profile:
        media_profiles.get_profile("nope")
    assert unknown_profile.value.code == "not_found"
    with pytest.raises(media_profiles.ProfileError):
        media_profiles.resolve_profile("documentary_16x9", {"magic": 1})


def test_thumbnails_are_drawn_by_the_graphics_renderer_and_registered(settings, db, tmp_path):
    plan = media_profiles.plan_thumbnail(db, item_id=ITEM_ID, aspect="16:9", settings=settings)
    assert plan["kind"] == "thumbnail-plan" and plan["applied"] is False
    assert plan["template"] == "wide" and plan["size"] == [1280, 720]
    assert plan["status"] == "planned" and plan["registered"] is False
    assert plan["exists"] is False and plan["cost_inr"] == 0.0
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0
    assert not Path(settings.media_root).exists() or not list(
        Path(settings.media_root).rglob("*.png")
    )

    made = media_profiles.make_thumbnail(
        db, item_id=ITEM_ID, aspect="16:9", settings=settings, screenshot=shot, now=NOW
    )
    assert made["kind"] == "thumbnail-render" and made["applied"] is True
    assert made["status"] == "ready" and made["template"] == "wide"
    assert (made["width"], made["height"]) == (1280, 720)
    assert made["bytes"] > 0 and made["created"] is True
    assert made["selected"] is True and made["newly_selected"] is True
    asset = made["asset"]
    assert asset["role"] == "thumbnail" and asset["kind"] == "png"
    assert asset["provider"] == "local-graphics"
    assert asset["licence"] == creative_studio.LOCAL_LICENCE
    assert asset["rights_reviewed"] is False and asset["selected"] is True
    assert asset["width"] == 1280 and asset["height"] == 720
    assert asset["detail"]["provenance"]["external"] is False
    assert asset["detail"]["aspect"] == "16:9" and asset["detail"]["template"] == "wide"
    assert Path(made["path"]).is_file()
    facts = library.measure(made["path"])
    assert (facts["kind"], facts["width"], facts["height"]) == ("png", 1280, 720)

    vertical = media_profiles.make_thumbnail(
        db, item_id=ITEM_ID, aspect="9:16", settings=settings, screenshot=shot, now=LATER
    )
    assert vertical["status"] == "ready" and vertical["template"] == "story"
    assert (vertical["width"], vertical["height"]) == (1080, 1920)
    assert vertical["asset_id"] != made["asset_id"]
    assert vertical["selected"] is False and vertical["newly_selected"] is False
    assert vertical["asset"]["detail"]["aspect"] == "9:16"
    # The first ready thumbnail stays the selected one.
    still = library.selected_for(db, ITEM_ID, "thumbnail")
    assert still and still["asset_id"] == made["asset_id"]

    after = media_profiles.plan_thumbnail(db, item_id=ITEM_ID, aspect="16:9", settings=settings)
    assert after["registered"] is True and after["exists"] is True
    dry = media_profiles.make_thumbnail(
        db, item_id=ITEM_ID, aspect="16:9", settings=settings, apply=False
    )
    assert dry["kind"] == "thumbnail-plan" and dry["applied"] is False

    with pytest.raises(media_profiles.ProfileError) as bad_aspect:
        media_profiles.make_thumbnail(db, item_id=ITEM_ID, aspect="4:3", settings=settings)
    assert "16:9" in str(bad_aspect.value)
    with pytest.raises(media_profiles.ProfileError) as no_item:
        media_profiles.make_thumbnail(db, item_id="itm_missing", aspect="16:9", settings=settings)
    assert no_item.value.code == "not_found"

    # An item with nothing stored to say is skipped, not drawn as an empty card.
    db.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, brief_id, event_id,"
        " current_version, locked, created_at, updated_at) VALUES ('itm_empty0001', 'brief', 'law',"
        " '', 'empty-test', 'idea', NULL, NULL, 0, 0, ?, ?)",
        (NOW, NOW),
    )
    db.commit()
    before_rows = db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0]
    skipped = media_profiles.make_thumbnail(
        db, item_id="itm_empty0001", aspect="16:9", settings=settings, screenshot=shot, now=NOW
    )
    assert skipped["status"] == "skipped" and skipped["applied"] is False
    assert skipped["asset"] is None and "nothing to draw" in skipped["detail"]
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == before_rows


# ==========================================================================
# MB5-03 / MB5-05 — worker, queue, probe, QC and the honest FFmpeg refusal
# ==========================================================================


def test_ffmpeg_status_is_honest_and_a_file_is_probed_from_its_own_header(tmp_path, settings):
    absent = worker.ffmpeg_status(settings, env=env_absent(tmp_path))
    assert absent["tool"] == "ffmpeg" and absent["state"] == "unavailable"
    assert absent["available"] is False
    assert absent["reason"] == "ffmpeg is not on PATH on this machine"
    assert "Approve and install" in absent["setup_hint"]
    assert absent["evidence"] == ["which ffmpeg -> not found"]
    assert absent["cost_inr"] == 0.0

    present = worker.ffmpeg_status(settings, env=env_with_ffmpeg(tmp_path))
    assert present["state"] == "available" and present["available"] is True
    assert present["path"] == "/fake/bin/ffmpeg"
    assert "7.1-fake" in present["version"]
    assert present["encoder"] == "libx264" and present["software_encoder"] == "libx264"
    assert present["hardware_encoder"] == ""
    assert "aac" in present["encoders"]
    assert present["ffprobe"] == "/fake/bin/ffprobe"
    assert any("ffmpeg -hide_banner -version" in line for line in present["evidence"])

    film = tmp_path / "film.mp4"
    film.write_bytes(mp4_bytes(1280, 720, 12.5))
    probed = worker.probe_file(film, settings=settings)
    assert probed["state"] == "probed" and probed["exists"] is True
    assert probed["file_kind"] == "mp4"
    assert (probed["width"], probed["height"]) == (1280, 720)
    assert abs(probed["duration_seconds"] - 12.5) < 0.01
    assert probed["bytes"] == film.stat().st_size and len(probed["sha256"]) == 64
    assert probed["mime"] == "video/mp4"

    missing = worker.probe_file(tmp_path / "absent.mp4", settings=settings)
    assert missing["state"] == "missing" and missing["exists"] is False
    blank = worker.probe_file("", settings=settings)
    assert blank["state"] == "missing" and blank["detail"] == "no file path was given"
    picture = tmp_path / "still.png"
    picture.write_bytes(png_bytes(320, 240))
    not_video = worker.probe_file(picture, settings=settings)
    assert not_video["state"] == "not_video" and not_video["file_kind"] == "png"


def test_render_jobs_are_queued_idempotently_and_leased(tmp_path, settings, db):
    project = video_studio.open_project(db, ITEM_ID, template=FORMAT_ID, now=NOW)
    db.commit()
    project_id = project["project_id"]

    queued = worker.enqueue_render(
        db, project_id, idempotency_key="key-1", settings=settings, actor="owner", now=NOW
    )
    assert queued["created"] is True
    job_id = queued["job_id"]
    assert job_id == deterministic_id("job", worker.RENDER_KIND, project_id, "documentary_16x9", "key-1")
    assert queued["profile_id"] == "documentary_16x9"
    assert queued["profile"]["width"] == 1280 and queued["profile"]["height"] == 720
    assert queued["canvas_note"] == ""
    assert "outside any web request" in queued["detail"]
    job = queued["job"]
    assert job["kind"] == worker.RENDER_KIND == "media.render"
    assert job["status"] == "queued" and job["attempts"] == 0
    assert job["payload"]["project_id"] == project_id
    assert job["payload"]["stages"] == list(video_studio.STAGES)
    assert job["payload"]["profile"]["caption_style"] == "srt"
    assert _audits(db, "media.render.enqueued") == 1

    # Queueing renders nothing: no media asset, no film, no project status change.
    assert db.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0
    assert list(Path(settings.media_root).rglob("*.mp4")) == []
    assert video_studio.require_project(db, project_id)["render_state"] == "not_attempted"

    again = worker.enqueue_render(
        db, project_id, idempotency_key="key-1", settings=settings, actor="owner", now=LATER
    )
    assert again["created"] is False and again["job_id"] == job_id
    assert again["job"]["status"] == "queued"
    assert "already exists" in again["detail"]
    assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind = ?", (worker.RENDER_KIND,)).fetchone()[0] == 1

    other = worker.enqueue_render(
        db, project_id, idempotency_key="key-2", settings=settings, now=LATER
    )
    assert other["created"] is True and other["job_id"] != job_id
    unkeyed = worker.enqueue_render(db, project_id, settings=settings, now=LATER)
    assert unkeyed["created"] is True and unkeyed["job_id"].startswith("rnd_")

    # A profile that disagrees with the project's canvas says so at queue time.
    mismatched = worker.enqueue_render(
        db, project_id, profile_id="short_9x16", settings=settings, now=LATER
    )
    assert mismatched["created"] is True
    assert "project canvas is 1280x720" in mismatched["canvas_note"]
    assert "short_9x16" in mismatched["canvas_note"]

    with pytest.raises(media_assets.MediaError) as no_project:
        worker.enqueue_render(db, "vid_missing", settings=settings, now=NOW)
    assert no_project.value.code == "not_found"
    with pytest.raises(media_assets.MediaError) as bad_profile:
        worker.enqueue_render(db, project_id, profile_id="nope", settings=settings, now=NOW)
    assert bad_profile.value.code == "not_found"
    with pytest.raises(media_assets.MediaError) as bad_override:
        worker.enqueue_render(
            db, project_id, overrides={"width": 10}, settings=settings, now=NOW
        )
    assert bad_override.value.code == "invalid_request" and bad_override.value.errors
    with pytest.raises(media_assets.MediaError) as bad_stage:
        worker.enqueue_render(db, project_id, stages=["magic"], settings=settings, now=NOW)
    assert bad_stage.value.code == "invalid_request" and "magic" in str(bad_stage.value)

    listed = worker.list_render_jobs(db, project_id=project_id)
    assert {item["job_id"] for item in listed} >= {job_id, other["job_id"]}
    fetched = worker.get_render_job(db, job_id)
    assert fetched["job_id"] == job_id and fetched["kind"] == worker.RENDER_KIND
    with pytest.raises(media_assets.MediaError) as no_job:
        worker.get_render_job(db, "job_missing")
    assert no_job.value.code == "not_found"

    leased = worker.lease_job(db, job_id, worker="test-worker", now=LATER)
    assert leased["status"] == "running" and leased["attempts"] == 1
    assert leased["claimed_by"] == "test-worker" and leased["started_at"] == LATER
    assert _audits(db, "media.render.leased") == 1
    with pytest.raises(media_assets.MediaError) as double_lease:
        worker.lease_job(db, job_id, now=LATER)
    assert double_lease.value.code == "conflict"

    # A job of another kind is not a render job.
    foreign = JobStore(db).create("other.kind", "something else", payload={})
    db.commit()
    with pytest.raises(media_assets.MediaError) as foreign_job:
        worker.lease_job(db, foreign["job_id"], now=LATER)
    assert foreign_job.value.code == "not_found"


def test_qc_without_a_render_reports_not_measured_never_failed(tmp_path, settings, db):
    project = video_studio.open_project(db, ITEM_ID, template=FORMAT_ID, now=NOW)
    db.commit()
    profile = media_profiles.get_profile("documentary_16x9")
    qc = worker.build_qc(db, project["project_id"], profile=profile, settings=settings, now=NOW)
    assert qc["kind"] == "media-qc"
    assert qc["status"] == "incomplete" and qc["ok"] is True and qc["complete"] is False
    assert qc["counts"]["fail"] == 0 and qc["counts"]["not_measured"] == 7
    assert [check["name"] for check in qc["checks"]] == [
        "output file",
        "duration",
        "resolution",
        "frame rate",
        "loudness",
        "captions",
        "missing assets",
    ]
    assert all(check["status"] == "not_measured" for check in qc["checks"])
    by_name = {check["name"]: check for check in qc["checks"]}
    assert by_name["missing assets"]["detail"] == "the project has no scenes yet"
    assert by_name["frame rate"]["detail"].startswith("target 30 fps")
    assert by_name["loudness"]["target_lufs"] == -14.0
    assert qc["targets"]["width"] == 1280 and qc["targets"]["height"] == 720
    assert qc["targets"]["caption_style"] == "srt"
    assert qc["probe"]["state"] == "missing"
    assert "file header" in qc["basis"]
    assert worker.latest_qc(db, project_id=project["project_id"]) is None

    bare = worker.build_qc(db, project["project_id"], settings=settings, now=NOW)
    assert bare["targets"] == {} and bare["profile_id"] == ""
    bare_checks = {check["name"]: check for check in bare["checks"]}
    assert bare_checks["resolution"]["detail"] == "no export profile was attached"
    assert bare_checks["captions"]["detail"] == "no export profile was attached"

    with pytest.raises(media_assets.MediaError) as gone:
        worker.build_qc(db, "vid_missing", settings=settings, now=NOW)
    assert gone.value.code == "not_found"


def test_render_job_defers_honestly_when_ffmpeg_is_missing_and_waits_for_retry(
    tmp_path, settings, db
):
    project = video_studio.open_project(db, ITEM_ID, template=FORMAT_ID, now=NOW)
    db.commit()
    project_id = project["project_id"]
    queued = worker.enqueue_render(
        db, project_id, idempotency_key="no-ffmpeg", settings=settings, now=NOW
    )
    job_id = queued["job_id"]

    finished = worker.run_job(
        db, job_id, settings=settings, env=env_absent(tmp_path), now=NOW
    )
    assert finished["status"] == "deferred"
    assert "ffmpeg is not on PATH" in (finished["error"] or "")
    assert finished["attempts"] == 1
    assert finished["run_after"] == "2026-12-12T09:30:00+00:00"
    result = finished["result"]
    assert result["status"] == "deferred" and result["render_state"] == "unavailable"
    assert result["film"] == "" and result["export_asset_id"] == ""
    assert result["ffmpeg"]["state"] == "unavailable"
    assert "Approve and install" in result["setup_hint"]
    qc = result["qc"]
    assert qc["status"] == "incomplete" and qc["ok"] is True and qc["complete"] is False
    assert qc["counts"]["fail"] == 0 and qc["counts"]["not_measured"] == 7
    assert _audits(db, "media.render.finished") == 1
    # No export asset was made, so there is nothing to attach a stored QC report to yet.
    assert _audits(db, "media.render.qc_recorded") == 0
    assert db.execute("SELECT COUNT(*) FROM media_assets WHERE role = 'video_export'").fetchone()[0] == 0
    assert list(Path(settings.media_root).rglob("*.mp4")) == []

    # The job is not due before its retry time, and is due at it.
    early = worker.run_due(db, settings=settings, env=env_absent(tmp_path), now=LATER)
    assert early["count"] == 0 and early["processed"] == []
    assert "never inside a web request" in early["note"]
    retried = worker.run_due(db, settings=settings, env=env_absent(tmp_path), now=RETRY)
    assert retried["count"] == 1
    assert retried["processed"][0]["job_id"] == job_id
    assert retried["processed"][0]["status"] == "deferred"
    reloaded = worker.get_render_job(db, job_id)
    assert reloaded["attempts"] == 2 and reloaded["status"] == "deferred"

    latest = worker.latest_qc(db, project_id=project_id)
    assert latest is not None and latest["source"] == "render_job"
    assert latest["job_id"] == job_id and latest["status"] == "incomplete"


def _prepare_drawn_project(db, settings, *, template: str = FORMAT_ID) -> dict:
    """Open a project, cut it, and draw every frame through the screenshot seam."""
    project = video_studio.open_project(db, ITEM_ID, template=template, now=NOW)
    db.commit()
    board = video_studio.storyboard_stage(db, project["project_id"], settings=settings, now=NOW)
    assert not board.get("blocked") and board.get("scenes", 0) > 0
    drawn = video_studio.frames_stage(
        db, project["project_id"], settings=settings, screenshot=shot, now=NOW
    )
    assert drawn["complete"] is True and drawn["ready"] == drawn["count"] > 0
    return project


def test_render_job_finishes_ok_with_a_passed_qc_and_a_video_export_asset(
    tmp_path, settings, db
):
    project = _prepare_drawn_project(db, settings)
    project_id = project["project_id"]
    queued = worker.enqueue_render(
        db, project_id, idempotency_key="full-1", settings=settings, now=NOW
    )
    job_id = queued["job_id"]
    runner = ffmpeg_shaped_runner()

    def pipeline(conn, pid, *, settings=None, stages=None, profile=None, job=None):
        return video_studio.run(
            conn,
            pid,
            settings=settings,
            stages=("assemble",),
            apply=True,
            fps=int(profile["fps"]),
            crf=int(profile["crf"]),
            preset=str(profile["preset"]),
            subtitle_style=str(profile["caption_style"]),
            capabilities=PRESENT_CAPS,
            runner=runner,
            min_free_mb=0,
            now=NOW,
        )

    finished = worker.run_job(
        db,
        job_id,
        settings=settings,
        pipeline=pipeline,
        env=env_with_ffmpeg(tmp_path),
        now=NOW,
    )
    assert finished["status"] == "ok", finished.get("error")
    assert finished["message"].startswith("rendered ")
    assert finished["error"] == ""
    assert runner.calls, "the pipeline reached the encoder seam"
    result = finished["result"]
    assert result["status"] == "ok" and result["render_state"] == "ready"
    film = Path(result["film"])
    assert film.is_file() and film.suffix == ".mp4"
    assert result["probe"]["state"] == "probed" and result["probe"]["file_kind"] == "mp4"
    assert (result["probe"]["width"], result["probe"]["height"]) == (1280, 720)
    assert result["ffmpeg"]["state"] == "available"
    assert result["ffmpeg"]["encoder"] == "libx264"

    qc = result["qc"]
    assert qc["status"] == "passed" and qc["ok"] is True and qc["complete"] is True
    assert qc["counts"]["fail"] == 0 and qc["counts"]["not_measured"] == 2
    checks = {check["name"]: check for check in qc["checks"]}
    assert checks["output file"]["status"] == "pass"
    assert checks["duration"]["status"] == "pass"
    assert checks["resolution"]["status"] == "pass"
    assert checks["frame rate"]["status"] == "not_measured"
    assert checks["loudness"]["status"] == "not_measured"
    assert checks["captions"]["status"] == "pass" and checks["captions"]["cues"] >= 1
    assert checks["missing assets"]["status"] == "pass"
    assert qc["planned_seconds"] > 0 and qc["planned_scenes"] > 0
    assert qc["output_path"] == str(film)
    assert qc["targets"] == {
        "width": 1280,
        "height": 720,
        "fps": 30,
        "video_bitrate_kbps": 6000,
        "audio_bitrate_kbps": 160,
        "audio_loudness_lufs": -14.0,
        "caption_style": "srt",
    }

    asset = library.get_asset(db, result["export_asset_id"])
    assert asset is not None
    assert asset["role"] == "video_export" and asset["kind"] == "mp4"
    assert asset["provider"] == "ffmpeg" and asset["status"] == library.STATUS_READY
    assert asset["path"] == str(film) and asset["rights_reviewed"] is False
    assert asset["detail"]["provenance"]["external"] is False
    assert asset["detail"]["project_id"] == project_id
    assert asset["detail"]["profile_id"] == "documentary_16x9"
    assert asset["detail"]["qc_report"]["status"] == "passed"

    assert _audits(db, "media.render.leased") >= 1
    assert _audits(db, "media.render.qc_recorded") == 1
    assert _audits(db, "media.render.finished") == 1
    latest = worker.latest_qc(db, project_id=project_id)
    assert latest["source"] == "render_job" and latest["job_id"] == job_id
    assert latest["status"] == "passed" and latest["ok"] is True

    # Idempotency holds after success and a finished job cannot be leased again.
    again = worker.enqueue_render(
        db, project_id, idempotency_key="full-1", settings=settings, now=LATER
    )
    assert again["created"] is False and again["job_id"] == job_id
    assert again["job"]["status"] == "ok"
    with pytest.raises(media_assets.MediaError) as done:
        worker.lease_job(db, job_id, now=LATER)
    assert done.value.code == "conflict"


def test_qc_failure_turns_the_job_into_an_error_with_the_measured_reason(tmp_path, settings, db):
    # A vertical project assembled under the 16:9 profile: the header says 1080x1920, the profile
    # asks 1280x720, and QC must fail the resolution check rather than call it done.
    project = _prepare_drawn_project(db, settings, template=VERTICAL_ID)
    project_id = project["project_id"]
    queued = worker.enqueue_render(
        db, project_id, profile_id="documentary_16x9", settings=settings, now=NOW
    )
    assert "project canvas is 1080x1920" in queued["canvas_note"]
    job_id = queued["job_id"]

    def pipeline(conn, pid, *, settings=None, stages=None, profile=None, job=None):
        return video_studio.run(
            conn,
            pid,
            settings=settings,
            stages=("assemble",),
            apply=True,
            fps=int(profile["fps"]),
            crf=int(profile["crf"]),
            preset=str(profile["preset"]),
            subtitle_style=str(profile["caption_style"]),
            capabilities=PRESENT_CAPS,
            runner=ffmpeg_shaped_runner(),
            min_free_mb=0,
            now=NOW,
        )

    finished = worker.run_job(
        db, job_id, settings=settings, pipeline=pipeline, env=env_with_ffmpeg(tmp_path), now=NOW
    )
    assert finished["status"] == "error"
    assert "resolution" in (finished["error"] or "")
    result = finished["result"]
    assert result["status"] == "error"
    qc = result["qc"]
    assert qc["status"] == "failed" and qc["ok"] is False and qc["complete"] is False
    by_name = {check["name"]: check for check in qc["checks"]}
    assert by_name["resolution"]["status"] == "fail"
    assert "1080x1920" in by_name["resolution"]["detail"]
    assert "1280x720" in by_name["resolution"]["detail"]
    assert qc["counts"]["fail"] == 1
    # The file that exists is still registered, with the failed QC attached, and is not selectable.
    asset = library.get_asset(db, result["export_asset_id"])
    assert asset is not None and asset["detail"]["qc_report"]["status"] == "failed"
    latest = worker.latest_qc(db, project_id=project_id)
    assert latest["status"] == "failed" and latest["job_status"] == "error"


def test_a_stopped_pipeline_defers_the_job_and_a_bad_payload_fails_it(tmp_path, settings, db):
    project = video_studio.open_project(db, ITEM_ID, template=FORMAT_ID, now=NOW)
    db.commit()
    project_id = project["project_id"]
    queued = worker.enqueue_render(
        db, project_id, idempotency_key="stopped", settings=settings, now=NOW
    )
    job_id = queued["job_id"]

    def stopping_pipeline(conn, pid, **kwargs):
        return {
            "stages": [
                {"stage": "frames", "skipped": True, "reason": "the memory floor was reached"}
            ],
            "stopped_at": "frames",
            "warnings": ["frames were not drawn: the memory floor was reached"],
        }

    stopped = worker.run_job(
        db, job_id, settings=settings, pipeline=stopping_pipeline, env=env_absent(tmp_path), now=NOW
    )
    assert stopped["status"] == "deferred"
    assert stopped["error"] == "the memory floor was reached"
    assert stopped["run_after"] == "2026-12-12T09:30:00+00:00"
    assert stopped["result"]["reason"] == "the memory floor was reached"
    assert stopped["result"]["qc"]["status"] == "incomplete"
    assert stopped["result"]["export_asset_id"] == ""

    # A job whose payload carries an invalid profile is finished as an error, not crashed on.
    store = JobStore(db)
    bad = store.create(
        worker.RENDER_KIND,
        "broken render",
        payload={"project_id": project_id, "profile": {"profile_id": "broken", "aspect": "4:3"}},
    )
    db.commit()
    failed = worker.run_job(
        db, bad["job_id"], settings=settings, env=env_absent(tmp_path), now=LATER
    )
    assert failed["status"] == "error"
    assert "no valid export profile" in (failed["error"] or "")
    assert failed["result"]["status"] == "error"


# ==========================================================================
# MB5-06 — Remotion decision
# ==========================================================================


def test_remotion_decision_is_recorded_and_never_adopted_automatically(tmp_path):
    no_node = remotion.remotion_decision(env=env_absent(tmp_path))
    assert no_node["tool"] == "remotion" and no_node["adopted"] is False
    assert no_node["available"] is False
    assert no_node["state"] == "unavailable" == remotion.STATE_NOT_INSTALLED
    assert no_node["node_installed"] is False
    assert "Node.js is not on PATH" in no_node["reason"]
    assert no_node["owner_confirmation_required"] is True
    assert "Remotion" in no_node["licence_note"]
    assert "never installed automatically" in no_node["install_policy"]
    assert no_node["evidence"][0] == "which node -> not found"
    assert "chromium-headless" in no_node["renderer_in_use"]
    assert no_node["cost_inr"] == 0.0

    with_node = remotion.remotion_decision(env=env_with_node(tmp_path))
    assert with_node["adopted"] is False and with_node["available"] is False
    assert with_node["state"] == "owner_confirmation_required"
    assert with_node["node_installed"] is True
    assert with_node["node_path"] == "/usr/local/bin/node"
    assert "Free License" in with_node["reason"]
    assert "Owner confirms" in with_node["required_confirmation"]
    assert with_node["evidence"] == [
        "which node -> /usr/local/bin/node",
        "which npx -> /usr/local/bin/npx",
    ]


# ==========================================================================
# Media JSON API — authenticated, CSRF on every POST, nothing renders in a request
# ==========================================================================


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
    return Settings.from_env()


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    assert page.status_code == 200
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _logged_in(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    _login(client, settings)
    return settings, client


def test_media_api_routes_enforce_auth_csrf_and_validation_and_never_render(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    anonymous = _client(settings)
    blocked = anonymous.get("/studio/api/media/export-profiles")
    assert blocked.status_code == 302 and "/login" in blocked.headers["Location"]

    settings, client = _logged_in(monkeypatch, tmp_path)
    entries = Path(settings.media_root) / "library" / "shot.png"
    entries.parent.mkdir(parents=True, exist_ok=True)
    entries.write_bytes(png_bytes(640, 360))
    connection = connect(settings.database_file)
    try:
        _seed_article(connection, now=NOW)
        project = video_studio.open_project(
            connection, ITEM_ID, template=FORMAT_ID, now=NOW
        )
        connection.commit()
        asset = library.register_asset(
            connection,
            entries,
            item_id=ITEM_ID,
            role="other",
            provider="pexels",
            licence="Pexels License",
            settings=settings,
            now=NOW,
        )
        campaign = campaigns.create_campaign(connection, title="API media campaign", actor="owner")
        connection.commit()
    finally:
        connection.close()
    project_id = project["project_id"]
    asset_id = asset["asset_id"]
    campaign_id = campaign["campaign_id"]

    csrf = _token(client.get("/studio/newsroom").text)
    headers = {"X-CSRF-Token": csrf}

    profiles = client.get("/studio/api/media/export-profiles").get_json()
    assert profiles["ok"] is True
    assert profiles["data"]["count"] == 2
    assert [p["profile_id"] for p in profiles["data"]["profiles"]] == [
        "documentary_16x9",
        "short_9x16",
    ]

    tts_state = client.get("/studio/api/media/tts/providers").get_json()
    assert tts_state["ok"] is True
    assert tts_state["data"]["state"] in tts.STATES
    assert tts_state["data"]["providers"][0]["provider_id"] == "piper"
    assert "local_voice_option" in tts_state["data"]
    assert tts_state["data"]["cost_inr"] == 0.0

    ffmpeg_state = client.get("/studio/api/media/ffmpeg").get_json()
    assert ffmpeg_state["ok"] is True
    assert ffmpeg_state["data"]["tool"] == "ffmpeg"
    assert ffmpeg_state["data"]["state"] in ("available", "unavailable")
    assert ffmpeg_state["data"]["cost_inr"] == 0.0

    remotion_state = client.get("/studio/api/media/remotion").get_json()
    assert remotion_state["ok"] is True
    assert remotion_state["data"]["tool"] == "remotion"
    assert remotion_state["data"]["adopted"] is False
    assert remotion_state["data"]["owner_confirmation_required"] is True

    listed = client.get(f"/studio/api/media/assets?item_id={ITEM_ID}").get_json()
    assert listed["ok"] is True and listed["data"]["count"] == 1
    assert listed["data"]["assets"][0]["asset_id"] == asset_id
    missing_only = client.get("/studio/api/media/assets?provenance=missing").get_json()
    assert [a["asset_id"] for a in missing_only["data"]["assets"]] == [asset_id]
    assert client.get("/studio/api/media/assets?limit=abc").status_code == 400

    report = client.get("/studio/api/media/provenance").get_json()
    assert report["data"]["total"] == 1
    assert report["data"]["external"] == 1 and report["data"]["external_missing"] == 1

    preview = client.get(f"/studio/api/media/assets/{asset_id}").get_json()
    assert preview["data"]["preview_type"] == "image"
    assert preview["data"]["external"] is True
    assert preview["data"]["provenance_complete"] is False
    assert len(preview["data"]["provenance_missing"]) == 5
    assert client.get("/studio/api/media/assets/ast_missing").status_code == 404

    # CSRF is required on every POST.
    no_csrf = client.post(
        f"/studio/api/media/assets/{asset_id}/provenance",
        json={
            "source": "Pexels photo 7",
            "licence_basis": "Pexels License",
            "restrictions": "editorial use only",
            "acquired_at": "2026-12-12",
            "permitted_uses": "video background",
        },
    )
    assert no_csrf.status_code == 400

    incomplete = client.post(
        f"/studio/api/media/assets/{asset_id}/provenance",
        json={"source": "Pexels photo 7", "licence_basis": "Pexels License"},
        headers=headers,
    )
    assert incomplete.status_code == 422
    assert incomplete.get_json()["error"]["code"] == "validation_error"
    assert incomplete.get_json()["error"]["details"]

    recorded = client.post(
        f"/studio/api/media/assets/{asset_id}/provenance",
        json={
            "source": "Pexels photo 7",
            "licence_basis": "Pexels License",
            "restrictions": "editorial use only",
            "acquired_at": "2026-12-12",
            "permitted_uses": "video background, thumbnail",
        },
        headers=headers,
    )
    assert recorded.status_code == 200
    data = recorded.get_json()["data"]
    assert data["complete"] is True
    assert data["provenance"]["permitted_uses"] == ["video background", "thumbnail"]
    assert data["asset"]["detail"]["provenance"]["external"] is True
    after = client.get(f"/studio/api/media/assets/{asset_id}").get_json()["data"]
    assert after["provenance_complete"] is True and after["provenance_missing"] == []

    bad_campaign = client.post(
        f"/studio/api/media/assets/{asset_id}/campaign",
        json={"campaign_id": "cmp_missing"},
        headers=headers,
    )
    assert bad_campaign.status_code == 404
    assert bad_campaign.get_json()["error"]["code"] == "not_found"
    linked = client.post(
        f"/studio/api/media/assets/{asset_id}/campaign",
        json={"campaign_id": campaign_id},
        headers=headers,
    )
    assert linked.status_code == 200
    assert linked.get_json()["data"]["campaign_id"] == campaign_id
    assert linked.get_json()["data"]["asset"]["detail"]["campaign_id"] == campaign_id
    by_campaign = client.get(f"/studio/api/media/assets?campaign_id={campaign_id}").get_json()
    assert [a["asset_id"] for a in by_campaign["data"]["assets"]] == [asset_id]
    extra_field = client.post(
        f"/studio/api/media/assets/{asset_id}/campaign",
        json={"campaign_id": campaign_id, "extra": 1},
        headers=headers,
    )
    assert extra_field.status_code == 422

    # No QC yet, no render jobs yet.
    assert client.get(f"/studio/api/media/qc?project_id={project_id}").get_json()["data"]["qc"] is None
    empty_jobs = client.get(f"/studio/api/media/render-jobs?project_id={project_id}").get_json()
    assert empty_jobs["data"]["count"] == 0
    assert client.get("/studio/api/media/render-jobs?limit=abc").status_code == 400

    no_csrf_job = client.post(
        "/studio/api/media/render-jobs", json={"project_id": project_id}
    )
    assert no_csrf_job.status_code == 400

    queued = client.post(
        "/studio/api/media/render-jobs",
        json={
            "project_id": project_id,
            "profile_id": "documentary_16x9",
            "idempotency_key": "api-key-1",
        },
        headers=headers,
    )
    assert queued.status_code == 201
    body = queued.get_json()["data"]
    job_id = body["job_id"]
    assert body["created"] is True and body["profile_id"] == "documentary_16x9"
    assert body["job"]["status"] == "queued" and body["job"]["kind"] == "media.render"

    again = client.post(
        "/studio/api/media/render-jobs",
        json={
            "project_id": project_id,
            "profile_id": "documentary_16x9",
            "idempotency_key": "api-key-1",
        },
        headers=headers,
    )
    assert again.status_code == 200
    assert again.get_json()["data"]["created"] is False
    assert again.get_json()["data"]["job_id"] == job_id

    fetched = client.get(f"/studio/api/media/render-jobs/{job_id}")
    assert fetched.status_code == 200
    assert fetched.get_json()["data"]["job_id"] == job_id
    assert fetched.get_json()["data"]["status"] == "queued"
    assert client.get("/studio/api/media/render-jobs/job_missing").status_code == 404
    listed_jobs = client.get(f"/studio/api/media/render-jobs?project_id={project_id}").get_json()
    assert listed_jobs["data"]["count"] == 1

    # Queueing through the API rendered nothing and wrote no media row.
    connection = connect(settings.database_file)
    try:
        export_rows = connection.execute(
            "SELECT COUNT(*) FROM media_assets WHERE role = 'video_export'"
        ).fetchone()[0]
        stored_project = video_studio.require_project(connection, project_id)
        queued_job = JobStore(connection).get(job_id)
    finally:
        connection.close()
    assert export_rows == 0
    assert list(Path(settings.media_root).rglob("*.mp4")) == []
    assert stored_project["render_state"] == "not_attempted"
    assert queued_job["status"] == "queued" and queued_job["attempts"] == 0

    missing_project = client.post(
        "/studio/api/media/render-jobs", json={"project_id": "vid_missing"}, headers=headers
    )
    assert missing_project.status_code == 404
    unknown_profile = client.post(
        "/studio/api/media/render-jobs",
        json={"project_id": project_id, "profile_id": "nope"},
        headers=headers,
    )
    assert unknown_profile.status_code == 404
    bad_override = client.post(
        "/studio/api/media/render-jobs",
        json={"project_id": project_id, "overrides": {"width": 10}},
        headers=headers,
    )
    assert bad_override.status_code == 400
    assert bad_override.get_json()["error"]["code"] == "invalid_request"
    assert bad_override.get_json()["error"]["details"]
    bad_stage = client.post(
        "/studio/api/media/render-jobs",
        json={"project_id": project_id, "stages": ["magic"]},
        headers=headers,
    )
    assert bad_stage.status_code == 400
    extra = client.post(
        "/studio/api/media/render-jobs",
        json={"project_id": project_id, "extra": 1},
        headers=headers,
    )
    assert extra.status_code == 422
