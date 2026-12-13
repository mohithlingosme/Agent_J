"""Tool detection tested against a stand-in machine, never against the developer's.

Nothing in :mod:`lexbrief.video.tools` is allowed to claim a capability it did not observe, so every
test here hands the module a fake environment — a PATH that may or may not have the binary, a ``run``
that prints a chosen banner — and checks what was reported. The groups are: reading a tool's own
output, the four FFmpeg states, a real test encode that measures its file, the rights honesty on
voices, the route table the studio reads, and the two guards that matter most: nothing is installed by
this platform, and nothing costs anything.
"""

from __future__ import annotations

import pathlib
import struct

import pytest

from lexbrief.storage.repo import connect
from lexbrief.video import tools


NOW = "2026-12-12T09:00:00+00:00"

FFMPEG_BANNER = (
    "ffmpeg version 7.1.1-essentials_build-www.gyan.dev Copyright (c) 2000-2024 the FFmpeg developers\n"
    "built with gcc 14.2.0\n"
)

ENCODER_TABLE = """File formats:
V..... = Video
A..... = Audio
S..... = Subtitle
-------
 Encoders:
  V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
  V....D libx264rgb           libx264 H.264 / AVC (codec h264)
  V....D h264_qsv             Intel Quick Sync Video H.264 encoder (codec h264)
  V....D libvpx-vp9           libvpx VP9 (codec vp9)
  A....D aac                  AAC (Advanced Audio Coding) (codec aac)
  A....D libmp3lame           libmp3lame MP3 (codec mp3)
"""

ANSWERS = {
    "-hide_banner -version": (0, FFMPEG_BANNER, ""),
    "-hide_banner -encoders": (0, ENCODER_TABLE, ""),
}


class FakeEnvironment:
    """A machine as a test describes it: a PATH, and answers that a binary would print.

    ``writes`` is keyed by the value after ``-c:v`` — the only argument that appears in a real encode
    and never in a version or encoder-list probe — so a test can say "this encode produced this file"
    without the fake writing anything during a read-only report.
    """

    def __init__(self, *, paths=None, answers=None, writes=None):
        self.paths = dict(paths or {})
        self.answers = dict(answers or {})
        self.writes = dict(writes or {})
        self.calls: list[list[str]] = []

    def environment(self, tmp_path=None):
        root = str(tmp_path or "")

        def which(name):
            return self.paths.get(str(name))

        def run(argv):
            argv = [str(item) for item in argv]
            self.calls.append(argv)
            if "-c:v" in argv and argv[-1].endswith(".mp4"):
                blob = self.writes.get(argv[argv.index("-c:v") + 1])
                if blob is not None:
                    target = pathlib.Path(argv[-1])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(blob)
            joined = " ".join(argv[1:])
            for needle, answer in self.answers.items():
                if needle in joined:
                    return answer
            return (0, "", "")

        environment = tools.ToolEnvironment(
            which=which,
            run=run,
            environ={},
            clock=lambda: NOW,
            temp_root=lambda: root,
        )
        # So a test can assert what the probe asked the machine, through the object it was handed.
        environment.calls = self.calls  # type: ignore[attr-defined]
        return environment


def mp4_bytes(*, seconds: float = 0.1, width: int = 128, height: int = 72) -> bytes:
    """A real ISO-BMFF header, because :func:`encode_check` measures the file it is handed."""

    def box(tag, body):
        return struct.pack(">I", 8 + len(body)) + tag + body

    movie = bytes([0]) + b"\x00\x00\x00" + struct.pack(">II", 0, 0)
    movie += struct.pack(">I", 1000) + struct.pack(">I", int(seconds * 1000)) + b"\x00" * 92
    track = bytes([0]) + b"\x00\x00\x00" + struct.pack(">III", 0, 0, 1) + b"\x00" * 4
    track += struct.pack(">I", 100) + b"\x00" * 8 + struct.pack(">hhh", 0, 0, 256) + b"\x00" * 2
    track += b"\x00" * 36 + struct.pack(">II", width << 16, height << 16)
    header = box(b"ftyp", b"isom\x00\x00\x02\x00isom")
    return header + box(b"moov", box(b"mvhd", movie) + box(b"trak", box(b"tkhd", track)))


# -- reading a tool's own output ---------------------------------------------


def test_only_the_encoders_this_platform_can_choose_are_looked_for():
    found = tools.parse_encoders(ENCODER_TABLE)
    assert found == ["h264_qsv", "libx264", "aac", "libvpx-vp9"], "the order of the whitelist, not the build"
    assert "libmp3lame" not in found, "an encoder assembly never calls is not reported"


def test_the_encoder_list_is_in_the_worksheets_order_not_the_builds():
    """Two different builds print the same codecs in different orders; the report must not shuffle."""
    shuffled = "\n".join(reversed(ENCODER_TABLE.strip().splitlines()))
    assert tools.parse_encoders(shuffled) == tools.parse_encoders(ENCODER_TABLE)


def test_a_build_that_printed_a_name_in_prose_is_not_an_encoder():
    assert tools.parse_encoders("this build supports h264_qsv according to its readme") == []
    assert tools.parse_encoders("") == []


def test_the_legend_lines_of_the_encoder_table_are_not_encoders():
    """``ffmpeg -encoders`` prints a key before the list; a key is not a capability anyone has."""
    legend = (
        "Encoders:\n"
        "  V..... = Video\n"
        "  A..... = Audio\n"
        "  .....D = Supports direct rendering method 1\n"
    )
    assert tools.parse_encoders(legend) == []


def test_the_version_is_read_from_the_tools_own_banner():
    assert tools.parse_version(FFMPEG_BANNER) == (
        "ffmpeg version 7.1.1-essentials_build-www.gyan.dev Copyright (c) 2000-2024 the FFmpeg"
        " developers"
    )
    assert tools.parse_version("no version line here") == ""


# -- ffmpeg: the four states --------------------------------------------------


def test_a_binary_that_is_not_on_path_is_reported_as_absent_with_an_owner_step():
    env = FakeEnvironment(paths={}).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is False
    assert report["reason"] == "ffmpeg is not on PATH on this machine"
    assert "never downloads a binary" in report["setup_hint"]
    assert report["evidence"] == ["which ffmpeg -> not found"]
    assert report["cost_inr"] == 0.0
    assert report["checked_at"] == NOW
    assert env.calls == [], "an absent binary is not asked questions"


def test_a_binary_that_will_not_answer_is_a_different_answer_from_an_absent_one():
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\broken\ffmpeg.exe"},
        answers={"-version": (1, "", "another dynamic library is missing")},
    ).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is False
    assert "did not print (exit 1)" in report["reason"]
    assert "dynamic library" in report["reason"]
    assert "repair" in report["setup_hint"].lower()


def test_a_build_with_none_of_the_encoders_we_use_is_not_usable_even_though_it_exists():
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers={
            "-hide_banner -version": (0, FFMPEG_BANNER, ""),
            "-hide_banner -encoders": (0, "Encoders:\n  V....D nothing_we_want\n", ""),
        },
    ).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is False
    assert report["encoders"] == []
    assert "listed none of the encoders" in report["reason"]


def test_a_full_build_names_the_encoders_it_has_and_chooses_quick_sync_when_it_offers_it():
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe", "ffprobe": r"C:\f\ffprobe.exe"},
        answers={
            "-hide_banner -version": (0, FFMPEG_BANNER, ""),
            "-hide_banner -encoders": (0, ENCODER_TABLE, ""),
        },
    ).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is True
    assert report["hardware_encoder"] == "h264_qsv"
    assert report["software_encoder"] == "libx264"
    assert report["encoder"] == "h264_qsv", "the assembly step is handed one decision, not two"
    assert report["ffprobe"].endswith("ffprobe.exe")
    assert "7.1.1" in report["version"]


def test_a_build_without_quick_sync_still_works_and_says_what_it_costs_in_time():
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers={
            "-hide_banner -version": (0, FFMPEG_BANNER, ""),
            "-hide_banner -encoders": (0, ENCODER_TABLE.replace("h264_qsv", "x264_qsv"), ""),
        },
    ).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is True
    assert report["hardware_encoder"] == ""
    assert report["encoder"] == "libx264"
    assert "libx264" in report["notes"] and "₹0" in report["notes"]


# -- the test encode ---------------------------------------------------------


def test_no_encode_is_attempted_when_there_is_nothing_to_run():
    env = FakeEnvironment().environment()
    check = tools.encode_check(env)
    assert check["tested"] is False and check["ok"] is False
    assert check["detail"] == "ffmpeg is not on PATH on this machine"
    assert env.calls == []


def test_a_test_encode_is_only_ok_when_a_real_movie_comes_out(tmp_path):
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers=ANSWERS,
        writes={"libx264": mp4_bytes()},
    ).environment(tmp_path)
    check = tools.encode_check(env, encoder="libx264")
    assert check["tested"] is True
    assert check["ok"] is True
    assert check["bytes"] > 0
    assert "128x72" in check["detail"]
    assert not (tmp_path / "lexbrief-video-probe").exists(), "the throwaway file is cleaned up"


def test_an_encoder_that_exits_zero_and_writes_nothing_is_reported_as_not_working(tmp_path):
    env = FakeEnvironment(paths={"ffmpeg": r"C:\f\ffmpeg.exe"}, answers=ANSWERS).environment(tmp_path)
    check = tools.encode_check(env, encoder="h264_qsv")
    assert check["ok"] is False and check["bytes"] == 0
    assert "did not produce a usable file" in check["detail"]
    assert "libx264" in check["fallback_hint"], "a failed hardware route must name the way out"
    assert "unproven" in check["fallback_hint"]


def test_a_probe_cannot_be_fooled_into_calling_a_zero_byte_file_a_video(tmp_path):
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers=ANSWERS,
        writes={"libx264": b""},
    ).environment(tmp_path)
    check = tools.encode_check(env, encoder="libx264")
    assert check["ok"] is False


def test_a_file_that_is_not_a_movie_is_not_called_an_encode(tmp_path):
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers=ANSWERS,
        writes={"libx264": b"MZ\x90\x00a portable executable, not a video"},
    ).environment(tmp_path)
    check = tools.encode_check(env, encoder="libx264")
    assert check["ok"] is False and check["bytes"] > 0
    assert not (tmp_path / "lexbrief-video-probe").exists()


# -- piper, and the rights it cannot decide ----------------------------------


def test_a_voice_found_on_disk_is_reported_as_unreviewed_because_the_engine_grants_nothing(tmp_path,
                                                                                         monkeypatch):
    monkeypatch.setenv("LEXBRIEF_VOICE_DIR", str(tmp_path / "voices"))
    voice = tmp_path / "voices" / "en_IN-indianmale-tlessa-medium.onnx"
    voice.parent.mkdir(parents=True)
    voice.write_bytes(b"\x00" * 42)
    (voice.with_suffix(".json")).write_text("{}", encoding="utf-8")
    env = FakeEnvironment(
        paths={"piper": r"C:\p\piper.exe"},
        answers={"--version": (0, "1.3.0\n", "")},
    ).environment()
    report = tools.piper_report(env)
    assert report["available"] is True
    assert report["voices"][0]["licence"] == ""
    assert report["voices"][0]["commercial_use"] == "unknown"
    assert report["voices"][0]["rights_reviewed"] is False
    assert report["voices"][0]["bytes"] == voice.stat().st_size
    assert report["voices"][0]["config"].endswith(".json")


def test_piper_installed_with_no_voices_is_not_a_narration_route():
    env = FakeEnvironment(
        paths={"piper": r"C:\p\piper.exe"},
        answers={"--version": (0, "1.3.0\n", "")},
    ).environment()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("LEXBRIEF_VOICE_DIR", str(pathlib.Path(__file__).parent / "no-such-dir"))
        report = tools.piper_report(env)
    assert report["available"] is False
    assert "holds no .onnx voice" in report["reason"]
    assert "commercially usable" in report["setup_hint"]


def test_a_missing_piper_says_so_and_still_lists_any_voice_already_on_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_VOICE_DIR", str(tmp_path / "voices"))
    (tmp_path / "voices").mkdir()
    (tmp_path / "voices" / "a_voice.onnx").write_bytes(b"\x00" * 10)
    env = FakeEnvironment().environment()
    report = tools.piper_report(env)
    assert report["available"] is False
    assert report["reason"] == "piper is not on PATH on this machine"
    assert len(report["voices"]) == 1
    assert "No model is downloaded" in report["setup_hint"]


# -- whisper.cpp ------------------------------------------------------------


def test_model_sizes_are_measured_from_the_file_and_not_quoted_from_a_readme(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_MODEL_DIR", str(tmp_path / "models"))
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "ggml-small.bin").write_bytes(b"\x00" * (3 * 1024 * 1024 + 7))
    env = FakeEnvironment(
        paths={"whisper-cli": r"C:\w\whisper-cli.exe"},
    ).environment()
    report = tools.whisper_report(env)
    assert report["available"] is True
    assert report["models"][0]["bytes"] == 3 * 1024 * 1024 + 7
    assert report["models"][0]["megabytes"] == 3.0, "rounded from what the file actually is"


def test_whisper_binaries_are_found_under_either_name_they_ship_under():
    for name in ("whisper-cli", "whisper-cpp"):
        env = FakeEnvironment(paths={name: rf"C:\w\{name}.exe"}).environment()
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setenv("LEXBRIEF_MODEL_DIR", str(pathlib.Path(__file__).parent / "nothing"))
            found = tools.whisper_report(env)
        assert found["path"].endswith(f"{name}.exe"), name
        assert "holds no ggml model file" in found["reason"], name


def test_an_absent_whisper_still_explains_that_captions_do_not_need_it():
    env = FakeEnvironment().environment()
    report = tools.whisper_report(env)
    assert report["available"] is False
    assert "storyboard's own timings" in report["setup_hint"]


# -- the combined answer -----------------------------------------------------


def bare_capabilities(tmp_path, monkeypatch, **kwargs):
    monkeypatch.setenv("LEXBRIEF_VOICE_DIR", str(tmp_path / "voices"))
    monkeypatch.setenv("LEXBRIEF_MODEL_DIR", str(tmp_path / "models"))
    env = FakeEnvironment(**kwargs).environment()
    return tools.capabilities(env=env, include_check=False)


def test_no_tool_being_installed_is_a_state_with_a_route_table_not_an_error(tmp_path, monkeypatch):
    report = bare_capabilities(tmp_path, monkeypatch)
    assert report["routes"]["storyboard"] is True, "text and arithmetic need no binary"
    assert report["routes"]["captions"] is True, "subtitles come from the storyboard's timings"
    assert report["routes"]["narrate"] is False
    assert report["routes"]["assemble"] is False
    assert report["routes"]["transcribe"] is False
    assert report["can_render"] is False
    assert report["cost_inr"] == 0.0
    assert report["installed_by_this_platform"] is False
    assert {item["tool"] for item in report["missing"]} >= {"ffmpeg", "piper", "whisper-cpp"}
    assert all(item["setup_hint"] and item["route"] for item in report["missing"])


def test_the_assembly_route_opens_when_the_encoder_is_measured_and_says_what_it_still_needs(
    tmp_path, monkeypatch
):
    report = bare_capabilities(
        tmp_path,
        monkeypatch,
        paths={"ffmpeg": r"C:\f\ffmpeg.exe", "ffprobe": r"C:\f\ffprobe.exe"},
        answers=ANSWERS,
    )
    assert report["routes"]["assemble"] is True
    assert report["encoder"] == "h264_qsv"
    assert report["hardware_encode"] is True
    assert report["ffmpeg"]["path"] == r"C:\f\ffmpeg.exe"
    assert report["ffmpeg"]["ffprobe"] == r"C:\f\ffprobe.exe"
    assert "ffmpeg" not in {item["tool"] for item in report["missing"]}
    # Drawing and assembling are separate answers: a machine can have one binary and not the other.
    assert report["can_render"] is (report["routes"]["draw"] and report["routes"]["assemble"])
    assert report["can_render"] is report["routes"]["draw"], "an encoder alone does not make a render"


def test_the_renderer_is_judged_by_the_same_probe_the_image_pipeline_uses(tmp_path, monkeypatch):
    report = bare_capabilities(tmp_path, monkeypatch)
    assert report["graphics"]["engine"] == "chromium-headless"
    assert "available" in report["graphics"]
    assert report["graphics"]["cost_inr"] == 0.0


def test_the_registry_is_read_without_probing_and_its_licence_comes_from_the_declaration():
    """The row is someone's last observation; the licence is a claim with a source, not a state."""
    conn = connect(":memory:")
    conn.execute(
        "INSERT INTO providers (provider_id, label, capability, cost_model, state, detail, updated_at)"
        " VALUES ('ffmpeg','FFmpeg (local assembly)','video','local','unchecked','measured once',?)"
        , (NOW,)
    )
    conn.execute(
        "INSERT INTO providers (provider_id, label, capability, cost_model, state, updated_at)"
        " VALUES ('piper','Piper TTS (local)','tts','local','unavailable',?)", (NOW,)
    )
    conn.execute(
        "INSERT INTO providers (provider_id, label, capability, cost_model, state, updated_at)"
        " VALUES ('something-else','Unrelated','image','free','ok',?)", (NOW,)
    )
    conn.commit()
    before = conn.execute("SELECT count(*) FROM providers").fetchone()[0]
    states = tools.registry_states(conn)

    assert set(states) == set(tools.PROVIDER_IDS), "exactly the video tools, and every one of them"
    assert "something-else" not in states, "an unrelated provider row is not this report's business"
    assert states["ffmpeg"]["state"] == "unchecked", "the table's own word, not a fresh guess"
    assert states["ffmpeg"]["detail"] == "measured once"
    assert states["piper"]["state"] == "unavailable"
    assert set(tools.PROVIDER_IDS) == {"ffmpeg", "piper", "whisper-cpp", "hf-ltx-2-3"}
    # Two ids have no row yet: they are reported as unlisted rather than invented as available.
    assert states["whisper-cpp"]["state"] == "not_listed"
    assert states["hf-ltx-2-3"]["state"] == "not_listed"
    assert states["ffmpeg"]["licence"] == "LGPL-2.1+ for a default build"
    assert "voice" in states["piper"]["licence"].lower()
    assert all(row["declared_source"] for row in states.values()), "a licence with no source is a guess"
    assert [states[k]["cost_model"] for k in ("ffmpeg", "piper", "whisper-cpp")] == ["local"] * 3
    space = states["hf-ltx-2-3"]
    assert space["cost_model"] == "free_account", "a free account is named as one, never as 'local'"
    assert "₹" not in space["quota_documented"], "no price is ever carried into a report"
    assert all(row["cost_model"] != "paid" for row in states.values())
    assert tools.registry_states(conn) == states, "a read, not a mutation"
    assert conn.execute("SELECT count(*) FROM providers").fetchone()[0] == before
    conn.close()


def test_a_registry_read_probing_nothing_does_not_need_the_tools_to_be_there():
    conn = connect(":memory:")
    conn.commit()
    states = tools.registry_states(conn)
    assert {row["state"] for row in states.values()} == {"not_listed"}
    assert all(row["automation"] for row in states.values())
    conn.close()


# -- what the owner is told --------------------------------------------------


def test_setup_steps_are_instructions_and_never_offer_to_do_it_for_them(tmp_path, monkeypatch):
    report = bare_capabilities(tmp_path, monkeypatch)
    steps = tools.setup_steps(report)
    assert len(steps) == len(report["missing"])
    joined = " ".join(steps).lower()
    for banned in ("i will install", "run this automatically", "buy", "subscription", "free trial"):
        assert banned not in joined
    assert all(step.startswith(item["tool"]) for step, item in zip(steps, report["missing"]))


def test_a_complete_machine_produces_no_setup_steps():
    report = {
        "missing": [],
        "ffmpeg": {"available": True, "hardware_encoder": "h264_qsv"},
    }
    assert tools.setup_steps(report) == []


def test_the_report_prints_every_tool_the_routes_and_a_zero_cost(tmp_path, monkeypatch):
    report = bare_capabilities(tmp_path, monkeypatch)
    text = tools.render_markdown(report)
    assert "# Video tool report" in text
    assert "cost: ₹0.00" in text
    assert "FFmpeg: unavailable" in text
    assert "routes: storyboard=yes" in text
    assert "narrate=no" in text
    assert "What the owner has to decide" in text
    assert "never automatic" in text or "never downloads" in text


def test_a_broken_command_is_an_observation_not_an_exception():
    code, out, err = tools.run_command(["definitely-not-an-installed-program-xyz"])
    assert code == 127 and out == "" and "did not start" in err


def test_the_probe_timeout_reports_itself_rather_than_hanging_a_render():
    env = FakeEnvironment(
        paths={"ffmpeg": r"C:\f\ffmpeg.exe"},
        answers={"-hide_banner -version": (124, "", "no answer in 25s")},
    ).environment()
    report = tools.ffmpeg_report(env)
    assert report["available"] is False
    assert "exit 124" in report["reason"]


def test_the_module_never_installs_and_never_reaches_the_network():
    source = (
        pathlib.Path(__file__).resolve().parents[1] / "lexbrief" / "video" / "tools.py"
    ).read_text(encoding="utf-8")
    for token in ("urllib", "requests", "http.client", "pip install", "download(",
                  "curl ", "Invoke-WebRequest", "cost_inr\": 1"):
        assert token not in source, f"tools.py should not contain {token!r}"


def test_the_environment_is_the_only_way_in_so_a_test_cannot_touch_the_real_machine():
    """Every probe function takes ``env``; none of them calls shutil.which at call time."""
    source = (
        pathlib.Path(__file__).resolve().parents[1] / "lexbrief" / "video" / "tools.py"
    ).read_text(encoding="utf-8")
    body = source.split("class ToolEnvironment", 1)[1]
    assert "shutil.which(" not in body
    assert "subprocess.run(" not in body
